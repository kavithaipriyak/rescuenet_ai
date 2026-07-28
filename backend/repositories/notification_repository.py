"""
repositories/notification_repository.py
=========================================
Async repository for Notification model (Member 1 schema).
Uses backend.models.member1_models.Notification.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.member1_models import Notification, NotificationType
from backend.repositories.base_repository import BaseRepository


class NotificationRepository(BaseRepository[Notification]):
    model = Notification

    async def list_by_user(
        self, user_id: str, *, limit: int = 50
    ) -> list[Notification]:
        """Return notifications for a specific user, newest first."""
        stmt = (
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def list_unread(self, user_id: str) -> list[Notification]:
        """Return all unread notifications for a user."""
        stmt = (
            select(Notification)
            .where(Notification.user_id == user_id, Notification.is_read.is_(False))
            .order_by(Notification.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def mark_read(self, notification: Notification) -> Notification:
        """Mark a notification as read."""
        return await self.update(notification, is_read=True)

    async def count_unread(self, user_id: str) -> int:
        """Return count of unread notifications for a user."""
        from sqlalchemy import func
        result = await self.db.execute(
            select(func.count()).select_from(Notification).where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
        )
        return result.scalar_one()
