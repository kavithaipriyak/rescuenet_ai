"""
repositories/user_repository.py
================================
Async repository for User model with auth-specific query methods.
Uses Member 1 schema from backend.models.member1_models.
"""
from __future__ import annotations

from sqlalchemy import select

from backend.models.member1_models import User, UserRole
from backend.repositories.base_repository import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        """Return the user with the given email (case-insensitive)."""
        stmt = select(User).where(User.email == email.lower().strip())
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_active(self, user_id: str) -> User | None:
        """Return user only if active."""
        user = await self.get(user_id)
        return user if (user and user.is_active) else None

    async def list_by_role(self, role: UserRole) -> list[User]:
        """Return all users with a given role."""
        stmt = select(User).where(User.role == role)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def email_exists(self, email: str) -> bool:
        """Return True when an account with this email already exists."""
        return await self.get_by_email(email) is not None

    async def deactivate(self, user: User) -> User:
        """Set is_active=False."""
        return await self.update(user, is_active=False)
