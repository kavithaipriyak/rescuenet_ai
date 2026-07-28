"""
repositories/receiver_repository.py
=====================================
Async repository for Receiver model (Member 1 schema).
Uses backend.models.member1_models.Receiver.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.member1_models import Receiver
from backend.repositories.base_repository import BaseRepository


class ReceiverRepository(BaseRepository[Receiver]):
    model = Receiver

    async def get_by_user(self, user_id: str) -> Receiver | None:
        """Return receiver profile for a given user_id."""
        stmt = select(Receiver).where(Receiver.user_id == user_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_with_location(self) -> list[Receiver]:
        """Return all receivers that have GPS coordinates (ready for matching)."""
        stmt = select(Receiver).where(
            Receiver.latitude.is_not(None),
            Receiver.longitude.is_not(None),
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_by_organization(self, query: str, *, limit: int = 50) -> list[Receiver]:
        """Search receivers by organization name."""
        stmt = (
            select(Receiver)
            .where(Receiver.organization_name.ilike(f"%{query}%"))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
