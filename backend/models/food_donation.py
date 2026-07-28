"""
models/food_donation.py
=======================
FoodDonation ORM model â€” a food intake record submitted by a restaurant.
Member 1 domain entity. Stores food safety analysis results inline.
"""
from __future__ import annotations

import enum
import uuid

from datetime import datetime
from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class FoodDonationStatus(str, enum.Enum):
    PENDING = "PENDING"
    SAFETY_CHECKED = "SAFETY_CHECKED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    MATCHED = "MATCHED"
    COLLECTED = "COLLECTED"
    EXPIRED = "EXPIRED"


class SafetyRating(str, enum.Enum):
    SAFE = "SAFE"
    UNSAFE = "UNSAFE"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class FoodDonation(TimestampMixin, Base):
    """
    A single food donation record from a restaurant.

    Stores:
    - Core food information (what, how much, when)
    - Food safety analysis results (inline snapshot from FoodAnalysisAgent)
    - Lifecycle status
    """

    __tablename__ = "food_donations"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )

    # Source restaurant
    restaurant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("restaurants.id", ondelete="SET NULL"), index=True
    )

    # Food information
    food_name: Mapped[str] = mapped_column(String(500), nullable=False)
    food_category: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    quantity_kg: Mapped[float | None] = mapped_column(Float)
    quantity_servings: Mapped[int | None] = mapped_column(Integer)
    storage_condition: Mapped[str] = mapped_column(String(30), default="ambient")
    prepared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # noqa: F821
    pickup_address: Mapped[str | None] = mapped_column(Text)
    pickup_lat: Mapped[float | None] = mapped_column(Float)
    pickup_lon: Mapped[float | None] = mapped_column(Float)
    special_instructions: Mapped[str | None] = mapped_column(Text)
    is_vegetarian: Mapped[bool] = mapped_column(Boolean, default=True)
    is_vegan: Mapped[bool] = mapped_column(Boolean, default=False)
    allergens: Mapped[str | None] = mapped_column(String(500))  # comma-separated

    # Food safety analysis snapshot (written by FoodSafetyAgent)
    safety_rating: Mapped[SafetyRating | None] = mapped_column(
        Enum(SafetyRating, name="safetyrating")
    )
    freshness_score: Mapped[float | None] = mapped_column(Float)
    confidence_score: Mapped[float | None] = mapped_column(Float)
    expiry_hours_estimated: Mapped[float | None] = mapped_column(Float)
    safety_notes: Mapped[str | None] = mapped_column(Text)
    safety_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821

    # Lifecycle
    status: Mapped[FoodDonationStatus] = mapped_column(
        Enum(FoodDonationStatus, name="fooddonationstatus"),
        nullable=False,
        default=FoodDonationStatus.PENDING,
    )

    # ORM relationships
    restaurant: Mapped["Restaurant | None"] = relationship(  # noqa: F821
        "Restaurant", back_populates="food_donations"
    )
    demand_predictions: Mapped[list["DemandPrediction"]] = relationship(  # noqa: F821
        "DemandPrediction", back_populates="food_donation", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<FoodDonation id={self.id!r} food={self.food_name!r} "
            f"status={self.status.value}>"
        )

