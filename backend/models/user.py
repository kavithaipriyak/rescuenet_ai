"""
models/user.py
==============
User ORM model – the central auth entity.
Roles: DONOR | RECEIVER | ADMIN
"""
from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, Enum, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class UserRole(str, enum.Enum):
    DONOR = "DONOR"
    RECEIVER = "RECEIVER"
    ADMIN = "ADMIN"


class User(TimestampMixin, Base):
    """Platform user with role-based access."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="userrole"), nullable=False, default=UserRole.DONOR
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Relationships (back-populated by child models)
    donor_profile: Mapped["DonorProfile | None"] = relationship(  # noqa: F821
        "DonorProfile", back_populates="user", uselist=False, lazy="select"
    )
    receiver_profile: Mapped["ReceiverProfile | None"] = relationship(  # noqa: F821
        "ReceiverProfile", back_populates="user", uselist=False, lazy="select"
    )
    donations: Mapped[list["Donation"]] = relationship(  # noqa: F821
        "Donation", back_populates="donor_user", lazy="select"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id!r} email={self.email!r} role={self.role.value}>"
