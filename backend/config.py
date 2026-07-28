"""
config.py
=========
Centralised application configuration for the RescueNet AI backend.

All settings are loaded from environment variables (or a .env file when
python-dotenv is installed).  Pydantic-settings validates and coerces
every value at startup so misconfiguration fails fast.

Usage::

    from backend.config import get_settings, Settings

    settings = get_settings()          # cached singleton
    print(settings.app_name)
    print(settings.food_agent_timeout)
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import List, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


logger = logging.getLogger("rescuenet.config")


class Settings(BaseSettings):
    """
    RescueNet AI application settings.

    All fields can be overridden via environment variables with the
    prefix ``RESCUENET_`` (case-insensitive).  Example::

        RESCUENET_DEBUG=true
        RESCUENET_FOOD_AGENT_TIMEOUT=60
    """

    model_config = SettingsConfigDict(
        env_prefix="RESCUENET_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # App metadata
    # ------------------------------------------------------------------
    app_name: str = Field(default="RescueNet AI", description="Application display name")
    app_version: str = Field(default="1.0.0", description="Semantic version string")
    environment: Literal["development", "staging", "production"] = Field(
        default="development", description="Deployment environment"
    )
    debug: bool = Field(default=False, description="Enable debug logging across all agents")

    # ------------------------------------------------------------------
    # Database (PostgreSQL via asyncpg)
    # ------------------------------------------------------------------
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:root@localhost:5432/rescuenet_ai",
        description="Async SQLAlchemy database URL (postgresql+asyncpg://...)",
    )
    db_echo: bool = Field(default=False, description="Echo SQL statements to stdout")
    db_pool_size: int = Field(default=5, ge=1, description="SQLAlchemy connection pool size")
    db_max_overflow: int = Field(default=10, ge=0, description="Max overflow connections")

    # ------------------------------------------------------------------
    # JWT
    # ------------------------------------------------------------------
    jwt_secret_key: str = Field(
        default="change-me-in-production-use-a-long-random-string",
        description="HMAC secret key for signing JWT tokens",
    )
    jwt_algorithm: str = Field(default="HS256", description="JWT signing algorithm")
    jwt_access_expire_minutes: int = Field(
        default=30, ge=1, description="Access token lifetime in minutes"
    )
    jwt_refresh_expire_days: int = Field(
        default=7, ge=1, description="Refresh token lifetime in days"
    )

    # ------------------------------------------------------------------
    # Admin seed account
    # ------------------------------------------------------------------
    admin_email: str = Field(
        default="admin@rescuenet.ai", description="Default admin account email"
    )
    admin_password: str = Field(
        default="Admin@1234!", description="Default admin account password"
    )

    # ------------------------------------------------------------------
    # API server
    # ------------------------------------------------------------------
    host: str = Field(default="0.0.0.0", description="Bind host for uvicorn")
    port: int = Field(default=8000, ge=1, le=65535, description="Bind port for uvicorn")
    allowed_origins: List[str] = Field(
        default=["*"],
        description="CORS allowed origins. Use specific domains in production.",
    )
    api_prefix: str = Field(default="/api/v1", description="Global API route prefix")

    # ------------------------------------------------------------------
    # Agent: FoodAnalysisAgent
    # ------------------------------------------------------------------
    food_agent_timeout: float = Field(
        default=30.0, ge=1.0, description="Timeout (seconds) for FoodAnalysisAgent.run()"
    )
    food_agent_retries: int = Field(
        default=2, ge=0, description="Max retries for FoodAnalysisAgent"
    )
    food_agent_min_safe_freshness: float = Field(
        default=40.0, ge=0.0, le=100.0,
        description="Freshness score below which food is flagged unsafe",
    )
    food_agent_min_safe_expiry_hours: float = Field(
        default=6.0, ge=0.0,
        description="Shelf-life hours below which food is flagged unsafe",
    )

    # ------------------------------------------------------------------
    # Agent: MatchingAgent
    # ------------------------------------------------------------------
    matching_agent_timeout: float = Field(
        default=15.0, ge=1.0, description="Timeout (seconds) for MatchingAgent.run()"
    )
    matching_agent_retries: int = Field(
        default=2, ge=0, description="Max retries for MatchingAgent"
    )
    matching_default_max_distance_km: float = Field(
        default=50.0, gt=0.0,
        description="Default distance cutoff used when caller omits max_distance_km",
    )
    matching_default_top_n: int = Field(
        default=5, ge=1, description="Default number of matches returned"
    )

    # ------------------------------------------------------------------
    # Agent: NotificationAgent
    # ------------------------------------------------------------------
    notification_agent_timeout: float = Field(
        default=20.0, ge=1.0, description="Timeout (seconds) for NotificationAgent.run()"
    )
    notification_agent_retries: int = Field(
        default=3, ge=0, description="Max retries for NotificationAgent"
    )
    notification_dlq_max_size: int = Field(
        default=500, ge=1, description="Maximum dead-letter queue capacity"
    )

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", description="Root log level"
    )
    log_format: str = Field(
        default="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        description="Python logging format string",
    )
    log_date_format: str = Field(
        default="%Y-%m-%dT%H:%M:%S",
        description="Date format for log records",
    )

    # ------------------------------------------------------------------
    # Validators
    # ------------------------------------------------------------------
    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, v: object) -> List[str]:
        """Accept comma-separated string or a list from env."""
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------
    @property
    def is_production(self) -> bool:
        """True when running in the production environment."""
        return self.environment == "production"

    @property
    def is_debug(self) -> bool:
        """True when debug mode is active (also enables agent debug logging)."""
        return self.debug or self.environment == "development"

    def configure_logging(self) -> None:
        """Apply the configured log level and format to the root logger."""
        logging.basicConfig(
            level=getattr(logging, self.log_level),
            format=self.log_format,
            datefmt=self.log_date_format,
        )
        logger.debug("Logging configured | level=%s env=%s", self.log_level, self.environment)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Return the cached application settings singleton.

    The settings object is constructed once (on first call) and reused for
    the lifetime of the process.  Use ``get_settings.cache_clear()`` in
    tests to reset the cache between test cases.

    Returns:
        Validated :class:`Settings` instance.
    """
    settings = Settings()
    settings.configure_logging()
    logger.info(
        "Settings loaded | app=%s version=%s env=%s",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )
    return settings
