"""
database/session.py
===================
FastAPI dependency that yields an AsyncSession per request.

Usage in a route or repository::

    from backend.database.session import DBSession

    @router.get("/items")
    async def get_items(db: DBSession) -> list[Item]:
        ...
"""
from __future__ import annotations

from typing import Annotated, AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.database import get_session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yield one AsyncSession per HTTP request, always closing it at the end.

    The session is NOT committed automatically; repositories and services
    must call ``db.commit()`` or ``db.rollback()`` explicitly.
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# Typed annotation for clean route signatures
DBSession = Annotated[AsyncSession, Depends(get_db)]
