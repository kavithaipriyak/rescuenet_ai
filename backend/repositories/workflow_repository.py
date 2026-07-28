"""
repositories/workflow_repository.py
=====================================
Async repository for WorkflowHistory model.
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.workflow import WorkflowHistory
from backend.orchestrator.context import DonationContext, ExecutionStep
from backend.repositories.base_repository import BaseRepository


class WorkflowRepository(BaseRepository[WorkflowHistory]):
    model = WorkflowHistory

    async def list_by_donation(self, donation_id: str) -> list[WorkflowHistory]:
        """Return all workflow steps for a donation in chronological order."""
        stmt = (
            select(WorkflowHistory)
            .where(WorkflowHistory.donation_id == donation_id)
            .order_by(WorkflowHistory.started_at)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def bulk_create_from_context(
        self, donation_id: str, ctx: DonationContext
    ) -> list[WorkflowHistory]:
        """
        Bulk-insert all ExecutionStep records from a DonationContext.

        Args:
            donation_id: The persisted Donation.id to link steps to.
            ctx:         Completed DonationContext with execution_history.

        Returns:
            List of persisted WorkflowHistory rows.
        """
        rows: list[WorkflowHistory] = []
        for step in ctx.execution_history:
            row = WorkflowHistory(
                donation_id=donation_id,
                workflow_run_id=ctx.donation_id,
                step_name=step.step_name,
                state=step.status,
                duration_ms=step.duration_ms,
                details=json.dumps(step.details) if step.details else None,
                error=step.error,
                started_at=step.started_at,
                completed_at=step.completed_at,
            )
            self.db.add(row)
            rows.append(row)
        await self.db.flush()
        return rows
