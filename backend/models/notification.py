"""
models/notification.py
======================
NotificationRecord â€“ persisted delivery receipt for every notification
sent by the NotificationAgent.
"""
from __future__ import annotations

import uuid

from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, TimestampMixin


class NotificationRecord(TimestampMixin, Base):
    """Persisted record of a notification delivery attempt."""

    __tablename__ = "notification_records"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    donation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("donations.id", ondelete="CASCADE"), index=True
    )
    # Agent-assigned notification ID
    notification_id: Mapped[str | None] = mapped_column(String(36), index=True)

    # Recipient
    recipient_id: Mapped[str] = mapped_column(String(255), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(20), nullable=False)  # receiver | donor
    recipient_contact: Mapped[str | None] = mapped_column(String(255))

    # Delivery
    channel: Mapped[str] = mapped_column(String(20), nullable=False)   # email | sms | push
    status: Mapped[str] = mapped_column(String(20), nullable=False)     # sent | failed | queued
    subject: Mapped[str | None] = mapped_column(String(300))
    error: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821

    donation: Mapped["Donation | None"] = relationship(  # noqa: F821
        "Donation", back_populates="notification_records"
    )

    def __repr__(self) -> str:
        return (
            f"<NotificationRecord channel={self.channel!r} "
            f"status={self.status!r} recipient={self.recipient_id!r}>"
        )

