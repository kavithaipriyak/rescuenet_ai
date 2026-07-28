"""
alembic/env.py
==============
Alembic migration environment.

Supports both:
  - Offline mode (``alembic upgrade head --sql``) using the URL from alembic.ini.
  - Online async mode (``alembic upgrade head``) using asyncpg + run_sync.

Usage::

    # Generate a new auto-migration
    alembic revision --autogenerate -m "add restaurant table"

    # Apply all pending migrations
    alembic upgrade head

    # Roll back one step
    alembic downgrade -1
"""
from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# ---------------------------------------------------------------------------
# Import Member 1 models so metadata is populated before autogenerate runs
# ---------------------------------------------------------------------------
from backend.database.base import Base
from backend.models.member1_models import (
    User,
    FoodDonation,
    Receiver,
    Match,
    Notification,
    AgentLog,
)

# Alembic Config object
config = context.config

# Set up Python logging from the ini file
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Target metadata for autogenerate
target_metadata = Base.metadata


# ---------------------------------------------------------------------------
# Override DB URL from environment when available
# ---------------------------------------------------------------------------

def _get_url() -> str:
    """Prefer RESCUENET_DATABASE_URL env var; fall back to alembic.ini."""
    import os
    url = os.environ.get("RESCUENET_DATABASE_URL")
    if url:
        # Ensure asyncpg scheme
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url
    return config.get_main_option("sqlalchemy.url")


# ---------------------------------------------------------------------------
# Offline migrations
# ---------------------------------------------------------------------------


def run_migrations_offline() -> None:
    """
    Run migrations without a live DB connection.
    Emits SQL to stdout for review or piping to psql.
    """
    url = _get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


# ---------------------------------------------------------------------------
# Online (async) migrations
# ---------------------------------------------------------------------------


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations via run_sync."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _get_url()

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Entry point for online migrations."""
    asyncio.run(run_async_migrations())


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
