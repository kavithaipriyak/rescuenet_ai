"""
repositories/food_donation_repository.py
==========================================
Async repository for FoodDonation model (Member 1 schema).
Uses backend.models.member1_models.FoodDonation and FoodDonationStatus.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.member1_models import FoodDonation, FoodDonationStatus
from backend.repositories.base_repository import BaseRepository


class FoodDonationRepository(BaseRepository[FoodDonation]):
    model = FoodDonation

    async def list_by_donor(
        self, donor_id: str, *, limit: int = 50
    ) -> list[FoodDonation]:
        """Return donations for a specific donor, newest first."""
        stmt = (
            select(FoodDonation)
            .where(FoodDonation.donor_id == donor_id)
            .order_by(FoodDonation.created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_pending(self, *, limit: int = 100) -> list[FoodDonation]:
        """Return all PENDING donations oldest first."""
        stmt = (
            select(FoodDonation)
            .where(FoodDonation.status == FoodDonationStatus.PENDING)
            .order_by(FoodDonation.created_at)
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_available(self, *, limit: int = 100) -> list[FoodDonation]:
        """Return AVAILABLE donations ready for NGO matching."""
        stmt = (
            select(FoodDonation)
            .where(FoodDonation.status == FoodDonationStatus.AVAILABLE)
            .order_by(FoodDonation.expiry_time)
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_by_status(
        self, status: FoodDonationStatus, *, limit: int = 100
    ) -> list[FoodDonation]:
        """Return all donations with a specific status."""
        stmt = (
            select(FoodDonation)
            .where(FoodDonation.status == status)
            .order_by(FoodDonation.created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def mark_available(self, donation: FoodDonation) -> FoodDonation:
        """Advance status to AVAILABLE (food passed safety check)."""
        return await self.update(donation, status=FoodDonationStatus.AVAILABLE)

    async def mark_matched(self, donation: FoodDonation) -> FoodDonation:
        """Advance status to MATCHED."""
        return await self.update(donation, status=FoodDonationStatus.MATCHED)

    async def mark_collected(self, donation: FoodDonation) -> FoodDonation:
        """Advance status to COLLECTED."""
        return await self.update(donation, status=FoodDonationStatus.COLLECTED)

    async def mark_expired(self, donation: FoodDonation) -> FoodDonation:
        """Advance status to EXPIRED."""
        return await self.update(donation, status=FoodDonationStatus.EXPIRED)
