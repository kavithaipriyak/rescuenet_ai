"""
base_agent.py
=============
Abstract base class for all RescueNet AI agents.

All concrete agents must inherit from BaseAgent and implement
the abstract methods: execute(), validate(), and health_check().

Design goals:
- Dependency-injection-ready (accepts config/clients via __init__)
- Async-first
- Structured logging with agent context
- Consistent error handling via AgentException hierarchy
- Unit-test friendly (no hard-coded I/O side effects)
"""

from __future__ import annotations

import abc
import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Generic, Optional, TypeVar

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Type variables
# ---------------------------------------------------------------------------

InputT = TypeVar("InputT")    # Payload the agent receives
OutputT = TypeVar("OutputT")  # Payload the agent returns


# ---------------------------------------------------------------------------
# Shared data models
# ---------------------------------------------------------------------------


class AgentConfig(BaseModel):
    """Runtime configuration injected into every agent instance."""

    agent_name: str = Field(..., description="Human-readable agent name")
    version: str = Field(default="1.0.0", description="Agent version string")
    timeout_seconds: float = Field(
        default=30.0, ge=0.1, description="Maximum seconds allowed per execute() call"
    )
    max_retries: int = Field(
        default=3, ge=0, description="Retry attempts before raising a hard failure"
    )
    retry_delay_seconds: float = Field(
        default=1.0, ge=0.0, description="Seconds to wait between retries"
    )
    debug: bool = Field(default=False, description="Enable verbose debug logging")

    model_config = {"extra": "allow"}  # Allow subclass-specific settings


class AgentResult(BaseModel):
    """Envelope returned by every run() call."""

    run_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique identifier for this execution run",
    )
    agent_name: str = Field(..., description="Name of the agent that produced this result")
    success: bool = Field(..., description="Whether execution completed without error")
    data: Optional[Any] = Field(default=None, description="Agent-specific output payload")
    error: Optional[str] = Field(
        default=None, description="Error message when success=False"
    )
    duration_ms: float = Field(
        default=0.0, description="Wall-clock execution time in milliseconds"
    )
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp of result creation",
    )

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}


class HealthStatus(BaseModel):
    """Returned by health_check()."""

    agent_name: str
    healthy: bool
    message: str = ""
    checked_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    details: Dict[str, Any] = Field(default_factory=dict)

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class AgentException(Exception):
    """Base exception for all agent errors."""

    def __init__(
        self,
        message: str,
        agent_name: str = "unknown",
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message)
        self.agent_name = agent_name
        self.cause = cause
        self.timestamp = datetime.now(timezone.utc)

    def __str__(self) -> str:
        base = f"[{self.agent_name}] {super().__str__()}"
        if self.cause:
            base += f" | Caused by: {type(self.cause).__name__}: {self.cause}"
        return base


class AgentValidationError(AgentException):
    """Raised when agent input fails validation."""


class AgentExecutionError(AgentException):
    """Raised when agent execution fails unrecoverably."""


class AgentTimeoutError(AgentException):
    """Raised when execute() exceeds the configured timeout."""


# ---------------------------------------------------------------------------
# Abstract base agent
# ---------------------------------------------------------------------------


class BaseAgent(abc.ABC, Generic[InputT, OutputT]):
    """
    Abstract base class for all RescueNet AI agents.

    Subclasses must implement:
        - execute(payload: InputT) -> OutputT
        - validate(payload: InputT) -> bool
        - health_check() -> HealthStatus

    Built-in features (free for all subclasses):
        - Structured logging via ``self.logger``
        - Automatic retry with exponential back-off via ``_execute_with_retry()``
        - Configurable timeout enforcement in ``run()``
        - Consistent AgentResult envelope from ``run()``
    """

    def __init__(self, config: AgentConfig) -> None:
        """
        Initialise the agent with the supplied configuration.

        Args:
            config: AgentConfig instance with runtime settings.
        """
        self.config = config
        self.logger = self._build_logger()
        self._run_count: int = 0
        self._error_count: int = 0
        self.logger.info(
            "Agent initialised | version=%s timeout=%.1fs retries=%d",
            config.version,
            config.timeout_seconds,
            config.max_retries,
        )

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def execute(self, payload: InputT) -> OutputT:
        """
        Core business logic for this agent.

        Args:
            payload: The validated input object for this agent.

        Returns:
            Agent-specific output (type defined by the subclass).

        Raises:
            AgentExecutionError: On unrecoverable errors during execution.
        """

    @abc.abstractmethod
    async def validate(self, payload: InputT) -> bool:
        """
        Validate that *payload* meets the agent's preconditions.

        Args:
            payload: Raw input object.

        Returns:
            True when the payload is valid; False otherwise.

        Raises:
            AgentValidationError: When validation itself cannot be completed.
        """

    @abc.abstractmethod
    async def health_check(self) -> HealthStatus:
        """
        Verify that the agent and its dependencies are operational.

        Returns:
            HealthStatus with healthy=True when all checks pass.
        """

    # ------------------------------------------------------------------
    # Public orchestration
    # ------------------------------------------------------------------

    async def run(self, payload: InputT) -> AgentResult:
        """
        Orchestrate a complete agent execution with validation, retry,
        timeout enforcement, and result wrapping.

        This is the *preferred entry-point* for callers; execute() is the
        hook for subclass business logic.

        Args:
            payload: Raw input passed to validate() then execute().

        Returns:
            AgentResult envelope with success flag, output data, and metadata.
        """
        self._run_count += 1
        start_ms = time.monotonic() * 1_000
        run_id = str(uuid.uuid4())

        self.logger.info(
            "run() started | run_id=%s run_count=%d", run_id, self._run_count
        )

        try:
            # 1. Validate input
            is_valid = await self.validate(payload)
            if not is_valid:
                raise AgentValidationError(
                    "Payload failed validation",
                    agent_name=self.config.agent_name,
                )

            # 2. Execute with timeout
            result_data = await asyncio.wait_for(
                self._execute_with_retry(payload),
                timeout=self.config.timeout_seconds,
            )

            duration_ms = time.monotonic() * 1_000 - start_ms
            self.logger.info(
                "run() succeeded | run_id=%s duration_ms=%.1f", run_id, duration_ms
            )
            return AgentResult(
                run_id=run_id,
                agent_name=self.config.agent_name,
                success=True,
                data=result_data,
                duration_ms=duration_ms,
            )

        except asyncio.TimeoutError:
            self._error_count += 1
            duration_ms = time.monotonic() * 1_000 - start_ms
            msg = f"Execution timed out after {self.config.timeout_seconds}s"
            self.logger.error("run() timeout | run_id=%s", run_id)
            return AgentResult(
                run_id=run_id,
                agent_name=self.config.agent_name,
                success=False,
                error=msg,
                duration_ms=duration_ms,
            )

        except AgentException as exc:
            self._error_count += 1
            duration_ms = time.monotonic() * 1_000 - start_ms
            self.logger.error("run() agent error | run_id=%s error=%s", run_id, exc)
            return AgentResult(
                run_id=run_id,
                agent_name=self.config.agent_name,
                success=False,
                error=str(exc),
                duration_ms=duration_ms,
            )

        except Exception as exc:  # noqa: BLE001
            self._error_count += 1
            duration_ms = time.monotonic() * 1_000 - start_ms
            self.logger.exception(
                "run() unexpected error | run_id=%s error=%s", run_id, exc
            )
            return AgentResult(
                run_id=run_id,
                agent_name=self.config.agent_name,
                success=False,
                error=f"Unexpected error: {type(exc).__name__}: {exc}",
                duration_ms=duration_ms,
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _execute_with_retry(self, payload: InputT) -> OutputT:
        """
        Execute the agent with exponential-back-off retries.

        Args:
            payload: Validated input object.

        Returns:
            Output from the first successful execute() call.

        Raises:
            AgentExecutionError: After all retries are exhausted.
        """
        last_exc: Optional[Exception] = None
        total_attempts = self.config.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                self.logger.debug("Attempt %d/%d", attempt, total_attempts)
                return await self.execute(payload)

            except AgentValidationError:
                # Validation errors are never retried
                raise

            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                remaining = total_attempts - attempt
                if remaining > 0:
                    delay = self.config.retry_delay_seconds * (2 ** (attempt - 1))
                    self.logger.warning(
                        "Attempt %d/%d failed; retrying in %.2fs | error=%s",
                        attempt,
                        total_attempts,
                        delay,
                        exc,
                    )
                    await asyncio.sleep(delay)
                else:
                    self.logger.error("All %d attempts exhausted", total_attempts)

        raise AgentExecutionError(
            f"All {total_attempts} attempts failed",
            agent_name=self.config.agent_name,
            cause=last_exc,
        )

    def _build_logger(self) -> logging.Logger:
        """
        Build a logger namespaced to this agent instance.

        Returns:
            Configured :class:`logging.Logger`.
        """
        logger = logging.getLogger(
            f"rescuenet.agents.{self.config.agent_name}"
        )
        if not logger.handlers:
            handler = logging.StreamHandler()
            fmt = logging.Formatter(
                fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
            handler.setFormatter(fmt)
            logger.addHandler(handler)

        logger.setLevel(logging.DEBUG if self.config.debug else logging.INFO)
        return logger

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    @property
    def stats(self) -> Dict[str, Any]:
        """Return basic runtime statistics for this agent instance."""
        return {
            "agent_name": self.config.agent_name,
            "version": self.config.version,
            "run_count": self._run_count,
            "error_count": self._error_count,
            "success_rate": (
                round((self._run_count - self._error_count) / self._run_count, 4)
                if self._run_count
                else None
            ),
        }

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"name={self.config.agent_name!r} "
            f"version={self.config.version!r}>"
        )
