"""
models/workflow.py
==================
WorkflowHistory â€“ one row per state transition recorded by the
DonationOrchestrator's ExecutionStep list.
"""
from __future__ import annotations

import uuid

from datetime import datetime
from sqlalchemy import DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base


class WorkflowHistory(Base):
    """Persisted record of a single orchestration pipeline step."""

    __tablename__ = "workflow_histories"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    donation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("donations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_run_id: Mapped[str | None] = mapped_column(String(36), index=True)

    step_name: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(50), nullable=False)   # success | failed | skipped
    duration_ms: Mapped[float | None] = mapped_column(Float)
    details: Mapped[str | None] = mapped_column(Text)  # JSON-serialised dict
    error: Mapped[str | None] = mapped_column(Text)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # noqa: F821

    donation: Mapped["Donation"] = relationship(  # noqa: F821
        "Donation", back_populates="workflow_histories"
    )

    def __repr__(self) -> str:
        return f"<WorkflowHistory step={self.step_name!r} state={self.state!r}>"

