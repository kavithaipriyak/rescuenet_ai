"""
models/demand_prediction.py
============================
DemandPrediction ORM model â€” stores the output of the Demand Prediction
Agent for a specific food donation or area.
Member 1 domain entity.
"""
from __future__ import annotations

import uuid

from datetime import datetime
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class DemandPrediction(TimestampMixin, Base):
    """
    Demand prediction result produced for a food donation record.

    The agent estimates how many people/meals the donation can serve,
    urgency of redistribution, and optimal pickup window.
    """

    __tablename__ = "demand_predictions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )

    # Source donation (optional â€” predictions can also be area-level)
    food_donation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("food_donations.id", ondelete="CASCADE"), index=True
    )

    # Prediction inputs
    food_type: Mapped[str | None] = mapped_column(String(100))
    quantity_kg: Mapped[float | None] = mapped_column(Float)
    city: Mapped[str | None] = mapped_column(String(100), index=True)
    area: Mapped[str | None] = mapped_column(String(200))

    # Prediction outputs
    estimated_meals: Mapped[int | None] = mapped_column(Integer)
    estimated_beneficiaries: Mapped[int | None] = mapped_column(Integer)
    demand_score: Mapped[float | None] = mapped_column(Float)    # 0.0 â€“ 1.0
    urgency_score: Mapped[float | None] = mapped_column(Float)   # 0.0 â€“ 1.0
    confidence: Mapped[float | None] = mapped_column(Float)      # 0.0 â€“ 1.0
    recommended_ngos: Mapped[int | None] = mapped_column(Integer)  # count
    optimal_pickup_window: Mapped[str | None] = mapped_column(String(100))
    prediction_notes: Mapped[str | None] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(20), default="1.0.0")
    predicted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821

    # Relationship
    food_donation: Mapped["FoodDonation | None"] = relationship(  # noqa: F821
        "FoodDonation", back_populates="demand_predictions"
    )

    def __repr__(self) -> str:
        return (
            f"<DemandPrediction id={self.id!r} "
            f"demand={self.demand_score} urgency={self.urgency_score}>"
        )

