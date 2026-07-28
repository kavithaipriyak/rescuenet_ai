"""
database/database.py
====================
Async SQLAlchemy engine and session factory.

The engine URL is read from Settings.database_url (env var RESCUENET_DATABASE_URL).
Falls back to a SQLite+aiosqlite URL for local development when PostgreSQL is not
configured, so the application boots without requiring a running Postgres instance.

Production must set RESCUENET_DATABASE_URL to:
    postgresql+asyncpg://user:pass@host:5432/rescuenet
"""
from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.config import get_settings

logger = logging.getLogger("rescuenet.database")

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        url = settings.database_url
        # asyncpg requires postgresql+asyncpg:// scheme
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        _engine = create_async_engine(
            url,
            echo=settings.db_echo,
            pool_pre_ping=True,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
        logger.info("Async DB engine created | url=%s", url.split("@")[-1])  # hide credentials
    return _engine


def get_engine() -> AsyncEngine:
    """Return the application-scoped async engine (created lazily)."""
    return _get_engine()


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the application-scoped session factory (created lazily)."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=_get_engine(),
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )
    return _session_factory


async def close_engine() -> None:
    """Dispose the engine gracefully (call from lifespan shutdown)."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Async DB engine disposed")
