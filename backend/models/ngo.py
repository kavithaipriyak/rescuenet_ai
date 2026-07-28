"""
models/ngo.py
=============
NGO ORM model — represents an NGO / shelter that receives food donations.
Member 1 domain entity (NGO registration and capacity data;
NGO matching logic is Member 2 scope and is NOT implemented here).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, TimestampMixin


class NGO(TimestampMixin, Base):
    """An NGO or shelter registered to receive food donations."""

    __tablename__ = "ngos"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    registration_number: Mapped[str | None] = mapped_column(String(100), unique=True)
    contact_person: Mapped[str | None] = mapped_column(String(150))
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(100), index=True)
    state: Mapped[str | None] = mapped_column(String(100))
    pincode: Mapped[str | None] = mapped_column(String(20))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)

    # Capacity & preferences
    capacity_meals_per_day: Mapped[int | None] = mapped_column(Integer)
    capacity_kg_per_day: Mapped[float | None] = mapped_column(Float)
    accepts_non_veg: Mapped[bool] = mapped_column(Boolean, default=True)
    accepts_perishable: Mapped[bool] = mapped_column(Boolean, default=True)
    operating_hours: Mapped[str | None] = mapped_column(String(100))  # e.g. "08:00-20:00"
    urgency_level: Mapped[int] = mapped_column(Integer, default=5)   # 1-10

    # Status
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    def __repr__(self) -> str:
        return f"<NGO id={self.id!r} name={self.name!r} city={self.city!r}>"
