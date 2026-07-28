"""
repositories/donation_repository.py
=====================================
Async repository for Donation model with workflow-aware query methods.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.donation import Donation, DonationStatus
from backend.repositories.base_repository import BaseRepository


class DonationRepository(BaseRepository[Donation]):
    model = Donation

    async def get_by_workflow_run(self, workflow_run_id: str) -> Donation | None:
        """Return the donation linked to a specific orchestration run."""
        stmt = select(Donation).where(Donation.workflow_run_id == workflow_run_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_donor(self, donor_user_id: str, *, limit: int = 50) -> list[Donation]:
        """Return donations for a specific donor, newest first."""
        stmt = (
            select(Donation)
            .where(Donation.donor_user_id == donor_user_id)
            .order_by(Donation.created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_by_status(self, status: DonationStatus, *, limit: int = 100) -> list[Donation]:
        stmt = (
            select(Donation)
            .where(Donation.status == status)
            .order_by(Donation.created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def mark_status(self, donation: Donation, status: DonationStatus) -> Donation:
        """Update lifecycle status in-place."""
        return await self.update(donation, status=status)
