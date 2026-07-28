"""
repositories/demand_prediction_repository.py
=============================================
Async repository for DemandPrediction model.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.demand_prediction import DemandPrediction
from backend.repositories.base_repository import BaseRepository


class DemandPredictionRepository(BaseRepository[DemandPrediction]):
    model = DemandPrediction

    async def list_by_donation(self, food_donation_id: str) -> list[DemandPrediction]:
        stmt = (
            select(DemandPrediction)
            .where(DemandPrediction.food_donation_id == food_donation_id)
            .order_by(DemandPrediction.predicted_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def latest_for_donation(self, food_donation_id: str) -> DemandPrediction | None:
        stmt = (
            select(DemandPrediction)
            .where(DemandPrediction.food_donation_id == food_donation_id)
            .order_by(DemandPrediction.predicted_at.desc())
            .limit(1)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_city(self, city: str, *, limit: int = 50) -> list[DemandPrediction]:
        stmt = (
            select(DemandPrediction)
            .where(DemandPrediction.city.ilike(f"%{city}%"))
            .order_by(DemandPrediction.predicted_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_high_urgency(self, *, threshold: float = 0.7, limit: int = 20) -> list[DemandPrediction]:
        stmt = (
            select(DemandPrediction)
            .where(DemandPrediction.urgency_score >= threshold)
            .order_by(DemandPrediction.urgency_score.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
