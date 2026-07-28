"""
services/persistence_service.py
=================================
PersistenceService – translates a completed DonationContext into persisted
ORM rows using the Member 1 schema (FoodDonation + AgentLog).

This service does NOT modify any AI agent code. It only reads the
DonationContext that the DonationOrchestrator returned and converts it
to database records.
"""
from __future__ import annotations

import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.member1_models import (
    AgentLog,
    FoodDonation,
    FoodDonationStatus,
)
from backend.orchestrator.context import DonationContext, WorkflowStatus
from backend.repositories.food_donation_repository import FoodDonationRepository

logger = logging.getLogger("rescuenet.services.persistence")


class PersistenceService:
    """
    Saves a completed DonationContext to the relational database using the
    Member 1 6-table schema.

    Args:
        db: AsyncSession for this unit-of-work (caller commits/rolls back).
    """

    def __init__(self, db: AsyncSession) -> None:
        self._food_repo = FoodDonationRepository(db)
        self._db = db

    async def save_workflow_result(
        self,
        ctx: DonationContext,
        donor_user_id: str | None = None,
    ) -> FoodDonation:
        """
        Persist all results from a DonationContext in one transaction unit.

        Steps:
          1. Create a FoodDonation row with the analysis snapshot.
          2. Bulk-insert AgentLog rows from execution_history.
          3. Flush (caller must commit).

        Args:
            ctx:           Completed DonationContext.
            donor_user_id: Optional FK to the authenticated donor user.

        Returns:
            The created FoodDonation ORM instance.
        """
        logger.info(
            "Persisting workflow | donation_id=%s status=%s",
            ctx.donation_id,
            ctx.workflow_status.value,
        )

        # --- 1. Map final status ---
        status_map = {
            WorkflowStatus.COMPLETED: FoodDonationStatus.MATCHED,
            WorkflowStatus.FAILED: FoodDonationStatus.CANCELLED,
            WorkflowStatus.ANALYZING: FoodDonationStatus.PENDING,
            WorkflowStatus.MATCHING: FoodDonationStatus.MATCHED,
            WorkflowStatus.NOTIFYING: FoodDonationStatus.MATCHED,
        }
        db_status = status_map.get(ctx.workflow_status, FoodDonationStatus.CANCELLED)

        # --- 2. Build FoodDonation row ---
        analysis = ctx.analysis_result
        match = ctx.matching_result

        # Determine quantity string
        quantity_str: str | None = None
        if ctx.quantity_kg is not None:
            quantity_str = f"{ctx.quantity_kg} kg"

        food_donation = FoodDonation(
            donor_id=donor_user_id,
            food_name=ctx.food_description[:500],
            food_type=analysis.food_type if analysis else None,
            quantity=quantity_str,
            expiry_time=ctx.donor_reported_expiry,
            latitude=ctx.donor_lat,
            longitude=ctx.donor_lon,
            status=db_status,
        )
        food_donation = await self._food_repo.add(food_donation)
        logger.debug("FoodDonation row created | id=%s", food_donation.id)

        # --- 3. AgentLog rows from execution_history ---
        await self._bulk_create_agent_logs(ctx, food_donation.id)
        logger.debug("AgentLog rows created | count=%d", len(ctx.execution_history))

        return food_donation

    async def _bulk_create_agent_logs(
        self,
        ctx: DonationContext,
        donation_id: str,
    ) -> None:
        """Bulk-insert AgentLog rows from the DonationContext execution history."""
        for step in ctx.execution_history:
            log = AgentLog(
                agent_name=step.step_name,
                action=step.status,
                input_data={"donation_id": donation_id, "workflow_run_id": ctx.donation_id},
                output_data=step.details if isinstance(step.details, dict) else {},
                status="SUCCESS" if step.status != "failed" else "FAILED",
            )
            self._db.add(log)
        await self._db.flush()
