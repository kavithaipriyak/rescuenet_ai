"""
database/init_db.py
===================
Database initialisation helpers.

``create_tables()``   – Creates all tables defined in Base.metadata (dev / test).
``drop_tables()``     – Drops all tables (test teardown only).
``seed_admin()``      – Creates a default admin user if none exists.

In production, prefer Alembic migrations over ``create_tables()``.
Only the six Member 1 tables are registered with Base.metadata:
  users, food_donations, receivers, matches, notifications, agent_logs
"""
from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.base import Base
from backend.database.database import get_engine

logger = logging.getLogger("rescuenet.database.init_db")


async def create_tables() -> None:
    """Create all ORM-mapped tables that do not yet exist."""
    # Import Member 1 models so their classes register with Base.metadata
    import backend.models.member1_models  # noqa: F401

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables created / verified")


async def drop_tables() -> None:
    """Drop all tables – DANGEROUS, use only in tests."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    logger.warning("All database tables dropped")


async def seed_admin(db: AsyncSession) -> None:
    """
    Create a default ADMIN user for first-run convenience.

    Reads RESCUENET_ADMIN_EMAIL / RESCUENET_ADMIN_PASSWORD from settings.
    Skips silently when an admin already exists.
    """
    from backend.auth.password import hash_password
    from backend.config import get_settings
    from backend.models.member1_models import User, UserRole
    from backend.repositories.user_repository import UserRepository

    settings = get_settings()
    repo = UserRepository(db)

    existing = await repo.get_by_email(settings.admin_email)
    if existing:
        logger.debug("Admin user already exists – seed skipped")
        return

    admin = User(
        full_name="Admin",
        email=settings.admin_email,
        hashed_password=hash_password(settings.admin_password),
        role=UserRole.ADMIN,
        is_active=True,
    )
    db.add(admin)
    await db.commit()
    logger.info("Default admin user created | email=%s", settings.admin_email)
