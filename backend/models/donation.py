"""
models/donation.py
==================
Donation ORM model â€“ the core business entity.

Tracks: food info, quantity, expiry, analysis snapshot, matching snapshot,
donor details, and the workflow lifecycle status.
"""
from __future__ import annotations

import enum
import uuid

from datetime import datetime
from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class DonationStatus(str, enum.Enum):
    PENDING = "PENDING"
    ANALYZING = "ANALYZING"
    MATCHED = "MATCHED"
    NOTIFIED = "NOTIFIED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Donation(TimestampMixin, Base):
    """Persisted record for every food donation workflow run."""

    __tablename__ = "donations"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    # Links to orchestration run (donation_id from DonationContext)
    workflow_run_id: Mapped[str | None] = mapped_column(String(36), index=True)

    # Donor
    donor_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    donor_lat: Mapped[float | None] = mapped_column(Float)
    donor_lon: Mapped[float | None] = mapped_column(Float)
    donor_contact: Mapped[str | None] = mapped_column(String(255))

    # Food
    food_name: Mapped[str] = mapped_column(String(500), nullable=False)
    quantity_kg: Mapped[float | None] = mapped_column(Float)
    storage_condition: Mapped[str] = mapped_column(String(30), default="ambient")
    expiry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821

    # Food analysis snapshot
    food_type: Mapped[str | None] = mapped_column(String(100))
    freshness_score: Mapped[float | None] = mapped_column(Float)
    confidence_score: Mapped[float | None] = mapped_column(Float)
    expiry_hours: Mapped[float | None] = mapped_column(Float)
    is_safe: Mapped[bool | None] = mapped_column()
    analysis_notes: Mapped[str | None] = mapped_column(Text)

    # Matching snapshot
    matched_receiver_id: Mapped[str | None] = mapped_column(String(255))
    matched_receiver_name: Mapped[str | None] = mapped_column(String(255))
    match_score: Mapped[float | None] = mapped_column(Float)
    match_distance_km: Mapped[float | None] = mapped_column(Float)
    estimated_pickup: Mapped[str | None] = mapped_column(String(50))

    # Lifecycle
    status: Mapped[DonationStatus] = mapped_column(
        Enum(DonationStatus, name="donationstatus"),
        nullable=False,
        default=DonationStatus.PENDING,
    )
    notification_channel: Mapped[str | None] = mapped_column(String(20))

    # ORM relationships
    donor_user: Mapped["User | None"] = relationship(  # noqa: F821
        "User", back_populates="donations", foreign_keys=[donor_user_id]
    )
    workflow_histories: Mapped[list["WorkflowHistory"]] = relationship(  # noqa: F821
        "WorkflowHistory", back_populates="donation", cascade="all, delete-orphan"
    )
    notification_records: Mapped[list["NotificationRecord"]] = relationship(  # noqa: F821
        "NotificationRecord", back_populates="donation", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Donation id={self.id!r} food={self.food_name!r} status={self.status.value}>"

