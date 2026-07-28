"""
repositories/ngo_repository.py
================================
Async repository for NGO model.
(Matching logic is Member 2 scope — only registration queries here.)
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.ngo import NGO
from backend.repositories.base_repository import BaseRepository


class NGORepository(BaseRepository[NGO]):
    model = NGO

    async def get_by_email(self, email: str) -> NGO | None:
        result = await self.db.execute(
            select(NGO).where(NGO.email == email.lower().strip())
        )
        return result.scalar_one_or_none()

    async def list_active(self, *, city: str | None = None, limit: int = 100) -> list[NGO]:
        stmt = select(NGO).where(NGO.is_active.is_(True))
        if city:
            stmt = stmt.where(NGO.city.ilike(f"%{city}%"))
        stmt = stmt.order_by(NGO.urgency_level.desc()).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_verified(self, *, limit: int = 100) -> list[NGO]:
        stmt = (
            select(NGO)
            .where(NGO.is_verified.is_(True), NGO.is_active.is_(True))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_with_location(self) -> list[NGO]:
        """Return NGOs that have GPS coordinates (needed for distance matching)."""
        stmt = select(NGO).where(
            NGO.latitude.is_not(None),
            NGO.longitude.is_not(None),
            NGO.is_active.is_(True),
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
