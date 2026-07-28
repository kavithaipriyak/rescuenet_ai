"""
repositories/restaurant_repository.py
=======================================
Async repository for the Restaurant model.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.restaurant import Restaurant
from backend.repositories.base_repository import BaseRepository


class RestaurantRepository(BaseRepository[Restaurant]):
    model = Restaurant

    async def get_by_email(self, email: str) -> Restaurant | None:
        result = await self.db.execute(
            select(Restaurant).where(Restaurant.email == email.lower().strip())
        )
        return result.scalar_one_or_none()

    async def list_active(self, *, city: str | None = None, limit: int = 100) -> list[Restaurant]:
        stmt = select(Restaurant).where(Restaurant.is_active.is_(True))
        if city:
            stmt = stmt.where(Restaurant.city.ilike(f"%{city}%"))
        stmt = stmt.order_by(Restaurant.name).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_verified(self, *, limit: int = 100) -> list[Restaurant]:
        stmt = (
            select(Restaurant)
            .where(Restaurant.is_verified.is_(True), Restaurant.is_active.is_(True))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def search(self, query: str, *, limit: int = 20) -> list[Restaurant]:
        stmt = (
            select(Restaurant)
            .where(Restaurant.name.ilike(f"%{query}%"))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
