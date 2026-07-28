"""
models/receiver.py
==================
ReceiverProfile – organisation / shelter information for RECEIVER users.
Stores GPS coordinates so the MatchingAgent can compute distances.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class ReceiverProfile(TimestampMixin, Base):
    """Extended profile for food receivers (NGOs, shelters, food banks)."""

    __tablename__ = "receiver_profiles"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    organization: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(100))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    capacity_kg: Mapped[float | None] = mapped_column(Float, default=0.0)
    urgency_level: Mapped[int] = mapped_column(Integer, default=5)
    contact_email: Mapped[str | None] = mapped_column(String(255))

    user: Mapped["User"] = relationship("User", back_populates="receiver_profile")  # noqa: F821

    def __repr__(self) -> str:
        return f"<ReceiverProfile org={self.organization!r} lat={self.latitude} lon={self.longitude}>"
