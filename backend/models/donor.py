"""
models/donor.py
===============
DonorProfile – extra information about users with DONOR role.
"""
from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class DonorProfile(TimestampMixin, Base):
    """Extended profile for donors."""

    __tablename__ = "donor_profiles"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    organization: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(100))

    user: Mapped["User"] = relationship("User", back_populates="donor_profile")  # noqa: F821

    def __repr__(self) -> str:
        return f"<DonorProfile user_id={self.user_id!r}>"
