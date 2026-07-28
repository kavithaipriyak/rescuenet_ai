"""
dependencies/agents.py
======================
FastAPI dependency-injection factories for the RescueNet AI backend.

Pattern:
  - ``get_settings()``   – yields the cached Settings singleton.
  - ``get_agent_service()`` – yields the cached AgentService singleton.

Both are safe for concurrent async requests.  The AgentService is created
once at application startup (via ``lifespan`` in main.py) and stored in
``app.state``; the dependency simply reads from that state so there is
zero per-request construction overhead.

Usage in a route::

    from fastapi import Depends
    from backend.dependencies.agents import get_agent_service
    from backend.services.agent_service import AgentService

    @router.post("/analyze-food")
    async def analyze_food(
        body: FoodAnalysisRequest,
        service: AgentService = Depends(get_agent_service),
    ) -> FoodAnalysisResponse:
        return await service.analyze_food(body)
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, Request

from backend.config import Settings, get_settings
from backend.services.agent_service import AgentService

logger = logging.getLogger("rescuenet.dependencies")


# ---------------------------------------------------------------------------
# Settings dependency
# ---------------------------------------------------------------------------


def get_settings_dep() -> Settings:
    """
    FastAPI dependency that returns the cached Settings singleton.

    Wraps ``config.get_settings()`` so that it can be overridden in tests
    via ``app.dependency_overrides``.

    Returns:
        Validated :class:`Settings` instance.
    """
    return get_settings()


# Type alias for cleaner route signatures
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


# ---------------------------------------------------------------------------
# AgentService dependency
# ---------------------------------------------------------------------------


def get_agent_service(request: Request) -> AgentService:
    """
    FastAPI dependency that returns the AgentService stored on ``app.state``.

    The service is initialised once inside the ``lifespan`` context manager
    in ``main.py`` and attached to ``app.state.agent_service``.  This
    function simply retrieves it, ensuring all routes share the same
    pre-warmed agent instances.

    Args:
        request: The current FastAPI Request (injected by the DI system).

    Returns:
        The application-scoped :class:`AgentService` instance.

    Raises:
        RuntimeError: If the service has not been initialised (should never
                      happen in normal operation; indicates a startup bug).
    """
    service: AgentService | None = getattr(request.app.state, "agent_service", None)
    if service is None:
        logger.critical(
            "AgentService not found on app.state – was the lifespan handler executed?"
        )
        raise RuntimeError(
            "AgentService is not initialised. "
            "Ensure the FastAPI lifespan handler ran successfully."
        )
    return service


# Type alias for cleaner route signatures
AgentServiceDep = Annotated[AgentService, Depends(get_agent_service)]
