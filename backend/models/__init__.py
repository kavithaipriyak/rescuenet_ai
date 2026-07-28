"""
models/__init__.py
==================
Re-export ONLY the Member 1 ORM models so Alembic's env.py and the rest of
the application can import them via a single statement.

Only the six tables in the new schema are registered with SQLAlchemy:
  - users
  - food_donations
  - receivers
  - matches
  - notifications
  - agent_logs
"""
from backend.models.member1_models import (
    User,
    UserRole,
    FoodDonation,
    FoodDonationStatus,
    Receiver,
    Match,
    MatchStatus,
    Notification,
    NotificationType,
    AgentLog,
)

__all__ = [
    "User",
    "UserRole",
    "FoodDonation",
    "FoodDonationStatus",
    "Receiver",
    "Match",
    "MatchStatus",
    "Notification",
    "NotificationType",
    "AgentLog",
]
