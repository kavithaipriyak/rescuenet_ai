"""Initial Member 1 schema – 6 tables for RescueNet AI

Revision ID: 0001_initial_schema
Revises:
Create Date: 2025-01-15

Creates:
  users, food_donations, receivers, matches, notifications, agent_logs
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers
revision: str = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


# ── Helper: create ENUM safely ──────────────────────────────────────────────

def _create_enum(enum_name: str, values: list[str]) -> None:
    """
    Create a PostgreSQL ENUM type, silently skipping if it already exists.
    Prevents ``DuplicateObjectError`` on re-run.
    """
    conn = op.get_bind()
    # Check if the enum type already exists in pg_type
    result = conn.execute(
        sa.text(
            "SELECT 1 FROM pg_type WHERE typname = :enum_name"
        ),
        {"enum_name": enum_name},
    )
    if result.scalar():
        return  # already exists
    values_sql = ", ".join(f"'{v}'" for v in values)
    op.execute(f"CREATE TYPE {enum_name} AS ENUM ({values_sql})")


def _drop_enum(enum_name: str) -> None:
    """Drop an ENUM type if it exists (used in downgrade)."""
    op.execute(f"DROP TYPE IF EXISTS {enum_name}")


# ── Upgrade ─────────────────────────────────────────────────────────────────


def upgrade() -> None:
    # ── 1. Create ENUM types safely (no-op if already exist) ────────────────
    _create_enum("userrole", ["DONOR", "RECEIVER", "ADMIN"])
    _create_enum(
        "fooddonationstatus",
        ["PENDING", "AVAILABLE", "MATCHED", "COLLECTED", "EXPIRED", "CANCELLED"],
    )
    _create_enum("matchstatus", ["PENDING", "ACCEPTED", "REJECTED", "COMPLETED"])
    _create_enum("notificationtype", ["INFO", "ALERT", "MATCH", "REMINDER"])

    # ── 2. users ────────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "email", sa.String(255), nullable=False, unique=True,
        ),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column(
            "role",
            postgresql.ENUM(
                "DONOR", "RECEIVER", "ADMIN",
                name="userrole",
                create_type=False,  # already created above
            ),
            nullable=False,
            server_default="DONOR",
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default="true",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_users_email", "users", ["email"])

    # ── 3. food_donations ───────────────────────────────────────────────────
    op.create_table(
        "food_donations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "donor_id", sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("food_name", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("quantity", sa.String(100), nullable=True),
        sa.Column("food_type", sa.String(100), nullable=True),
        sa.Column("prepared_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expiry_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("location", sa.String(500), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "PENDING", "AVAILABLE", "MATCHED", "COLLECTED",
                "EXPIRED", "CANCELLED",
                name="fooddonationstatus",
                create_type=False,
            ),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_food_donations_donor_id", "food_donations", ["donor_id"])

    # ── 4. receivers ────────────────────────────────────────────────────────
    op.create_table(
        "receivers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False, unique=True,
        ),
        sa.Column("organization_name", sa.String(255), nullable=False),
        sa.Column("contact_number", sa.String(30), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_receivers_user_id", "receivers", ["user_id"])

    # ── 5. matches ──────────────────────────────────────────────────────────
    op.create_table(
        "matches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "donation_id", sa.String(36),
            sa.ForeignKey("food_donations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "receiver_id", sa.String(36),
            sa.ForeignKey("receivers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("distance_km", sa.Float(), nullable=True),
        sa.Column("match_score", sa.Float(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "PENDING", "ACCEPTED", "REJECTED", "COMPLETED",
                name="matchstatus",
                create_type=False,
            ),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_matches_donation_id", "matches", ["donation_id"])
    op.create_index("ix_matches_receiver_id", "matches", ["receiver_id"])

    # ── 6. notifications ────────────────────────────────────────────────────
    op.create_table(
        "notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id", sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "notification_type",
            postgresql.ENUM(
                "INFO", "ALERT", "MATCH", "REMINDER",
                name="notificationtype",
                create_type=False,
            ),
            nullable=False,
            server_default="INFO",
        ),
        sa.Column(
            "is_read", sa.Boolean(), nullable=False, server_default="false",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])

    # ── 7. agent_logs ───────────────────────────────────────────────────────
    op.create_table(
        "agent_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("agent_name", sa.String(100), nullable=False),
        sa.Column("action", sa.String(255), nullable=False),
        sa.Column("input_data", postgresql.JSON(), nullable=True),
        sa.Column("output_data", postgresql.JSON(), nullable=True),
        sa.Column(
            "status", sa.String(50), nullable=False, server_default="SUCCESS",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_agent_logs_agent_name", "agent_logs", ["agent_name"])


# ── Downgrade ───────────────────────────────────────────────────────────────


def downgrade() -> None:
    """Drop all 6 Member 1 tables and their ENUM types."""
    # Drop tables in reverse dependency order
    op.drop_table("agent_logs")
    op.drop_table("notifications")
    op.drop_table("matches")
    op.drop_table("receivers")
    op.drop_table("food_donations")
    op.drop_table("users")

    # Drop ENUMs (only if no other tables depend on them)
    _drop_enum("notificationtype")
    _drop_enum("matchstatus")
    _drop_enum("fooddonationstatus")
    _drop_enum("userrole")
