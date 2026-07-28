"""
models/member1_models.py
=========================
Member 1 ORM models for RescueNet AI.

Contains 6 tables:
  - users
  - food_donations
  - receivers
  - matches
  - notifications
  - agent_logs

All models use UUID string primary keys and are registered with Base.metadata
so Alembic can detect them automatically.
"""
from __future__ import annotations

import enum
import uuid

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class UserRole(str, enum.Enum):
    DONOR = "DONOR"
    RECEIVER = "RECEIVER"
    ADMIN = "ADMIN"


class FoodDonationStatus(str, enum.Enum):
    PENDING = "PENDING"
    AVAILABLE = "AVAILABLE"
    MATCHED = "MATCHED"
    COLLECTED = "COLLECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class MatchStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"


class NotificationType(str, enum.Enum):
    INFO = "INFO"
    ALERT = "ALERT"
    MATCH = "MATCH"
    REMINDER = "REMINDER"


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


class User(TimestampMixin, Base):
    """Platform user — donor, receiver, or admin."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="userrole", create_constraint=True),
        nullable=False,
        default=UserRole.DONOR,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Relationships
    food_donations: Mapped[list["FoodDonation"]] = relationship(
        "FoodDonation", back_populates="donor", lazy="select"
    )
    receiver_profile: Mapped["Receiver | None"] = relationship(
        "Receiver", back_populates="user", uselist=False, lazy="select"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification", back_populates="user", lazy="select"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id!r} email={self.email!r} role={self.role.value}>"


# ---------------------------------------------------------------------------
# Food Donations
# ---------------------------------------------------------------------------


class FoodDonation(TimestampMixin, Base):
    """A food donation record submitted by a donor."""

    __tablename__ = "food_donations"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    donor_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    food_name: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[str | None] = mapped_column(String(100))  # e.g. "5 kg", "10 servings"
    food_type: Mapped[str | None] = mapped_column(String(100))
    prepared_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expiry_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    location: Mapped[str | None] = mapped_column(String(500))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    status: Mapped[FoodDonationStatus] = mapped_column(
        Enum(FoodDonationStatus, name="fooddonationstatus", create_constraint=True),
        nullable=False,
        default=FoodDonationStatus.PENDING,
    )

    # Relationships
    donor: Mapped["User"] = relationship("User", back_populates="food_donations")
    matches: Mapped[list["Match"]] = relationship(
        "Match", back_populates="donation", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<FoodDonation id={self.id!r} food={self.food_name!r} status={self.status.value}>"


# ---------------------------------------------------------------------------
# Receivers
# ---------------------------------------------------------------------------


class Receiver(Base):
    """A receiver organisation (NGO / shelter) that can accept food donations."""

    __tablename__ = "receivers"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    organization_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_number: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(),
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="receiver_profile")
    matches: Mapped[list["Match"]] = relationship(
        "Match", back_populates="receiver", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Receiver id={self.id!r} org={self.organization_name!r}>"


# ---------------------------------------------------------------------------
# Matches
# ---------------------------------------------------------------------------


class Match(Base):
    """A match between a food donation and a receiver."""

    __tablename__ = "matches"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    donation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("food_donations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    receiver_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("receivers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    distance_km: Mapped[float | None] = mapped_column(Float)
    match_score: Mapped[float | None] = mapped_column(Float)
    status: Mapped[MatchStatus] = mapped_column(
        Enum(MatchStatus, name="matchstatus", create_constraint=True),
        nullable=False,
        default=MatchStatus.PENDING,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(),
    )

    # Relationships
    donation: Mapped["FoodDonation"] = relationship("FoodDonation", back_populates="matches")
    receiver: Mapped["Receiver"] = relationship("Receiver", back_populates="matches")

    def __repr__(self) -> str:
        return f"<Match id={self.id!r} score={self.match_score} status={self.status.value}>"


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------


class Notification(Base):
    """A notification sent to a user."""

    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    notification_type: Mapped[NotificationType] = mapped_column(
        Enum(NotificationType, name="notificationtype", create_constraint=True),
        nullable=False,
        default=NotificationType.INFO,
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(),
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="notifications")

    def __repr__(self) -> str:
        return f"<Notification id={self.id!r} title={self.title!r} read={self.is_read}>"


# ---------------------------------------------------------------------------
# Agent Logs
# ---------------------------------------------------------------------------


class AgentLog(Base):
    """Audit log for AI agent actions."""

    __tablename__ = "agent_logs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    agent_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(255), nullable=False)
    input_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="SUCCESS")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(),
    )

    def __repr__(self) -> str:
        return f"<AgentLog id={self.id!r} agent={self.agent_name!r} action={self.action!r}>"
