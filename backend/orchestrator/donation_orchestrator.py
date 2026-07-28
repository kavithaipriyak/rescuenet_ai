"""
orchestrator/donation_orchestrator.py
=====================================
DonationOrchestrator – coordinates the three AI agents through a linear
pipeline for a single food donation workflow.

Pipeline
--------
1. CREATED -> ANALYZING
   Call FoodAnalysisAgent via AgentService.analyze_food().
   Publish FoodAnalyzed event.
   If food is NOT safe, immediately transition to FAILED.

2. ANALYZING -> MATCHING
   Call MatchingAgent via AgentService.find_best_receivers().
   Publish MatchCompleted event.
   If no receivers matched, transition to FAILED.

3. MATCHING -> NOTIFYING
   Notify the best receiver (NotificationAgent).
   Notify the donor (NotificationAgent).
   Publish ReceiverNotified and DonorNotified events.

4. NOTIFYING -> COMPLETED
   Publish WorkflowCompleted event.

Each stage updates the DonationContext and records an ExecutionStep.
Any unhandled exception transitions the workflow to FAILED.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from backend.events.event_bus import EventBus
from backend.events.events import (
    DonationCreated,
    DonorNotified,
    FoodAnalyzed,
    MatchCompleted,
    ReceiverNotified,
    WorkflowCompleted,
)
from backend.orchestrator.context import (
    DonationContext,
    FoodAnalysisSnapshot,
    MatchResultSnapshot,
    NotificationSnapshot,
    WorkflowStatus,
)
from backend.orchestrator.workflow import WorkflowEngine, WorkflowTransitionError
from backend.schemas.food import FoodAnalysisRequest
from backend.schemas.matching import MatchRequest, ReceiverRequest
from backend.schemas.notification import NotifyRequest
from backend.services.agent_service import AgentService, AgentServiceError

logger = logging.getLogger("rescuenet.orchestrator.donation_orchestrator")


class DonationOrchestrator:
    """
    Coordinates FoodAnalysisAgent -> MatchingAgent -> NotificationAgent
    for a single food donation workflow.

    The orchestrator is application-scoped (stateless per-request) and is
    safe for concurrent async calls because each call operates on its own
    isolated DonationContext.

    Args:
        agent_service: Pre-initialised AgentService with all three agents.
        event_bus:     EventBus for publishing domain events.
        workflow:      WorkflowEngine instance (can be shared).
    """

    def __init__(
        self,
        agent_service: AgentService,
        event_bus: EventBus,
        workflow: Optional[WorkflowEngine] = None,
    ) -> None:
        self._svc = agent_service
        self._bus = event_bus
        self._wf = workflow or WorkflowEngine()
        logger.info("DonationOrchestrator initialised")

    # ------------------------------------------------------------------
    # Public entry-point
    # ------------------------------------------------------------------

    async def process(self, ctx: DonationContext) -> DonationContext:
        """
        Execute the full donation pipeline for *ctx*.

        Publishes DonationCreated immediately, then runs each stage.
        Returns the mutated context regardless of success or failure so
        the caller always receives an execution history.

        Args:
            ctx: Pre-populated DonationContext (status must be CREATED).

        Returns:
            The same DonationContext with all stages recorded.
        """
        logger.info(
            "process() started | donation_id=%s donor_id=%s",
            ctx.donation_id,
            ctx.donor_id,
        )

        # Publish initial event
        await self._bus.publish(
            DonationCreated(
                donation_id=ctx.donation_id,
                donor_id=ctx.donor_id,
                description=ctx.food_description,
                quantity_kg=ctx.quantity_kg,
                donor_lat=ctx.donor_lat,
                donor_lon=ctx.donor_lon,
            )
        )

        try:
            # Stage 1: Food Analysis
            await self._stage_analyze(ctx)
            if ctx.workflow_status.is_terminal():
                return await self._finalize(ctx)

            # Stage 2: Matching
            await self._stage_match(ctx)
            if ctx.workflow_status.is_terminal():
                return await self._finalize(ctx)

            # Stage 3: Notification
            await self._stage_notify(ctx)

        except WorkflowTransitionError as exc:
            logger.error(
                "Illegal workflow transition | donation_id=%s | %s",
                ctx.donation_id,
                exc,
            )
            self._wf.fail(ctx, str(exc))

        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "Unhandled error in orchestration | donation_id=%s",
                ctx.donation_id,
            )
            self._wf.fail(ctx, f"Unexpected orchestration error: {exc}")

        return await self._finalize(ctx)

    # ------------------------------------------------------------------
    # Pipeline stages
    # ------------------------------------------------------------------

    async def _stage_analyze(self, ctx: DonationContext) -> None:
        """
        Stage 1: CREATED -> ANALYZING.

        Calls FoodAnalysisAgent and stores results in ctx.analysis_result.
        Transitions to FAILED when the food is unsafe or the agent errors.

        Args:
            ctx: DonationContext in CREATED status.
        """
        step_start = datetime.now(timezone.utc)
        self._wf.transition(ctx, WorkflowStatus.ANALYZING)

        try:
            logger.debug(
                "Stage ANALYZING | donation_id=%s description=%r",
                ctx.donation_id,
                ctx.food_description[:60],
            )

            response = await self._svc.analyze_food(
                FoodAnalysisRequest(
                    description=ctx.food_description,
                    storage_condition=ctx.storage_condition,
                    donor_reported_expiry=ctx.donor_reported_expiry,
                    quantity_kg=ctx.quantity_kg,
                )
            )

            ctx.analysis_result = FoodAnalysisSnapshot(
                food_type=response.food_type,
                expiry_hours=response.expiry_hours,
                freshness=response.freshness,
                confidence=response.confidence,
                safe=response.safe,
                analysis_notes=response.analysis_notes,
                analysed_at=response.analysed_at,
            )

            ctx.record_step(
                "food_analysis",
                "success",
                step_start,
                details={
                    "food_type": response.food_type,
                    "safe": response.safe,
                    "freshness": response.freshness,
                    "confidence": response.confidence,
                },
            )

            await self._bus.publish(
                FoodAnalyzed(
                    donation_id=ctx.donation_id,
                    food_type=response.food_type,
                    expiry_hours=response.expiry_hours,
                    freshness=response.freshness,
                    confidence=response.confidence,
                    safe=response.safe,
                )
            )

            if not response.safe:
                reason = (
                    f"Food flagged unsafe: {response.analysis_notes or 'Safety check failed'}"
                )
                ctx.record_step("food_safety_gate", "failed", step_start, error=reason)
                self._wf.fail(ctx, reason)
                logger.warning(
                    "Food is UNSAFE – workflow aborted | donation_id=%s reason=%s",
                    ctx.donation_id,
                    reason,
                )

        except AgentServiceError as exc:
            error_msg = f"Food analysis agent error: {exc}"
            ctx.record_step("food_analysis", "failed", step_start, error=error_msg)
            self._wf.fail(ctx, error_msg)

    async def _stage_match(self, ctx: DonationContext) -> None:
        """
        Stage 2: ANALYZING -> MATCHING.

        Calls MatchingAgent with the food type and expiry from analysis.
        Stores the top-ranked receiver in ctx.matching_result.
        Transitions to FAILED when no receivers match.

        Args:
            ctx: DonationContext in ANALYZING status with analysis_result set.
        """
        step_start = datetime.now(timezone.utc)
        self._wf.transition(ctx, WorkflowStatus.MATCHING)

        if not ctx.receiver_pool:
            msg = "No candidate receivers provided in the request"
            ctx.record_step("matching", "failed", step_start, error=msg)
            self._wf.fail(ctx, msg)
            return

        try:
            analysis = ctx.analysis_result  # guaranteed non-None at this point
            receivers = [
                ReceiverRequest(
                    id=r["id"],
                    name=r.get("name", ""),
                    lat=r["lat"],
                    lon=r["lon"],
                    capacity_kg=r["capacity_kg"],
                    urgency_level=r["urgency_level"],
                    accepted_food_types=r.get("accepted_food_types", []),
                    metadata=r.get("metadata", {}),
                )
                for r in ctx.receiver_pool
            ]

            response = await self._svc.find_best_receivers(
                MatchRequest(
                    donation_kg=ctx.quantity_kg or 1.0,
                    donor_lat=ctx.donor_lat,
                    donor_lon=ctx.donor_lon,
                    food_type=analysis.food_type,
                    expiry_hours=analysis.expiry_hours,
                    receivers=receivers,
                )
            )

            ctx.record_step(
                "matching",
                "success",
                step_start,
                details={
                    "total_candidates": response.total_candidates,
                    "matched": len(response.matches),
                    "filtered": response.filtered_count,
                },
            )

            await self._bus.publish(
                MatchCompleted(
                    donation_id=ctx.donation_id,
                    total_candidates=response.total_candidates,
                    matched_count=len(response.matches),
                    best_receiver_id=response.matches[0].receiver_id
                    if response.matches
                    else "",
                    best_score=response.matches[0].score if response.matches else 0.0,
                )
            )

            if not response.matches:
                msg = "No receivers matched within the configured distance/capacity criteria"
                ctx.record_step("match_gate", "failed", step_start, error=msg)
                self._wf.fail(ctx, msg)
                return

            best = response.matches[0]
            # Look up contact info from the original pool
            receiver_contact = self._find_receiver_contact(
                ctx.receiver_pool, best.receiver_id
            )

            ctx.matching_result = MatchResultSnapshot(
                receiver_id=best.receiver_id,
                receiver_name=best.receiver_name,
                score=best.score,
                distance_km=best.distance_km,
                estimated_pickup=best.estimated_pickup,
                receiver_contact=receiver_contact,
                can_accept_food_type=best.can_accept_food_type,
            )

        except AgentServiceError as exc:
            error_msg = f"Matching agent error: {exc}"
            ctx.record_step("matching", "failed", step_start, error=error_msg)
            self._wf.fail(ctx, error_msg)

    async def _stage_notify(self, ctx: DonationContext) -> None:
        """
        Stage 3: MATCHING -> NOTIFYING -> COMPLETED.

        Notifies the best receiver first, then the donor.
        Records both receipts in context.  Notification failures are
        recorded but do NOT prevent COMPLETED status (delivery errors
        go to the DLQ for retry).

        Args:
            ctx: DonationContext in MATCHING status with matching_result set.
        """
        step_start = datetime.now(timezone.utc)
        self._wf.transition(ctx, WorkflowStatus.NOTIFYING)

        match = ctx.matching_result  # guaranteed non-None

        analysis = ctx.analysis_result
        food_summary = (
            f"{analysis.food_type} "
            f"({ctx.quantity_kg or '?'} kg, "
            f"freshness {analysis.freshness:.0f}/100)"
            if analysis
            else ctx.food_description
        )

        # ---- Notify receiver ----
        recv_step_start = datetime.now(timezone.utc)
        try:
            recv_resp = await self._svc.notify_receiver(
                NotifyRequest(
                    channel=ctx.notification_channel,
                    recipient_type="receiver",
                    recipient_id=match.receiver_id,
                    recipient_contact=match.receiver_contact or match.receiver_id,
                    subject="Food Donation Available for Pick-Up",
                    body=(
                        f"A food donation is ready for collection:\n"
                        f"  Item   : {food_summary}\n"
                        f"  Pickup : {match.estimated_pickup}\n"
                        f"  Distance: {match.distance_km:.1f} km\n\n"
                        f"Please confirm pick-up via the RescueNet app."
                    ),
                )
            )
            ctx.receiver_notification = NotificationSnapshot(
                notification_id=recv_resp.notification_id,
                channel=recv_resp.channel,
                recipient_id=recv_resp.recipient_id,
                recipient_type="receiver",
                status=recv_resp.status,
                error=recv_resp.error,
            )
            ctx.record_step(
                "notify_receiver",
                "success",
                recv_step_start,
                details={"status": recv_resp.status, "notif_id": recv_resp.notification_id},
            )
            await self._bus.publish(
                ReceiverNotified(
                    donation_id=ctx.donation_id,
                    receiver_id=match.receiver_id,
                    channel=ctx.notification_channel,
                    notification_id=recv_resp.notification_id,
                    status=recv_resp.status,
                )
            )

        except AgentServiceError as exc:
            logger.warning(
                "Receiver notification failed | donation_id=%s error=%s",
                ctx.donation_id,
                exc,
            )
            ctx.record_step(
                "notify_receiver",
                "failed",
                recv_step_start,
                error=str(exc),
            )

        # ---- Notify donor ----
        donor_step_start = datetime.now(timezone.utc)
        try:
            donor_resp = await self._svc.notify_donor(
                NotifyRequest(
                    channel=ctx.notification_channel,
                    recipient_type="donor",
                    recipient_id=ctx.donor_id,
                    recipient_contact=ctx.donor_contact,
                    subject="Your Donation Has Been Matched!",
                    body=(
                        f"Great news! Your donation of {food_summary} has been matched.\n"
                        f"  Receiver : {match.receiver_name or match.receiver_id}\n"
                        f"  Score    : {match.score:.2f}\n"
                        f"  Distance : {match.distance_km:.1f} km\n"
                        f"  Pickup   : {match.estimated_pickup}\n\n"
                        f"Thank you for helping redistribute food!"
                    ),
                )
            )
            ctx.donor_notification = NotificationSnapshot(
                notification_id=donor_resp.notification_id,
                channel=donor_resp.channel,
                recipient_id=donor_resp.recipient_id,
                recipient_type="donor",
                status=donor_resp.status,
                error=donor_resp.error,
            )
            ctx.record_step(
                "notify_donor",
                "success",
                donor_step_start,
                details={"status": donor_resp.status, "notif_id": donor_resp.notification_id},
            )
            await self._bus.publish(
                DonorNotified(
                    donation_id=ctx.donation_id,
                    donor_id=ctx.donor_id,
                    channel=ctx.notification_channel,
                    notification_id=donor_resp.notification_id,
                    status=donor_resp.status,
                )
            )

        except AgentServiceError as exc:
            logger.warning(
                "Donor notification failed | donation_id=%s error=%s",
                ctx.donation_id,
                exc,
            )
            ctx.record_step(
                "notify_donor",
                "failed",
                donor_step_start,
                error=str(exc),
            )

        # Transition to COMPLETED regardless of notification delivery outcome
        self._wf.transition(ctx, WorkflowStatus.COMPLETED)
        ctx.mark_completed()

    # ------------------------------------------------------------------
    # Finalization
    # ------------------------------------------------------------------

    async def _finalize(self, ctx: DonationContext) -> DonationContext:
        """
        Publish WorkflowCompleted and ensure completed_at is set.

        Args:
            ctx: DonationContext in a terminal state.

        Returns:
            The finalised DonationContext.
        """
        if not ctx.completed_at:
            ctx.mark_completed() if ctx.workflow_status == WorkflowStatus.COMPLETED \
                else ctx.mark_failed(ctx.error or "Unknown error")

        await self._bus.publish(
            WorkflowCompleted(
                donation_id=ctx.donation_id,
                final_status=ctx.workflow_status.value,
                duration_ms=ctx.total_duration_ms,
                error=ctx.error,
                steps_executed=ctx.steps_executed,
            )
        )

        logger.info(
            "process() finished | donation_id=%s status=%s duration_ms=%.1f steps=%d",
            ctx.donation_id,
            ctx.workflow_status.value,
            ctx.total_duration_ms,
            ctx.steps_executed,
        )
        return ctx

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_receiver_contact(
        receiver_pool: list, receiver_id: str
    ) -> str:
        """
        Locate the contact string for a receiver in the raw pool dict list.

        Tries the 'contact' key first (added by the donation API schema),
        falls back to the receiver_id itself.

        Args:
            receiver_pool: List of raw receiver dicts from the API request.
            receiver_id:   The receiver to look up.

        Returns:
            Contact string or receiver_id as fallback.
        """
        for r in receiver_pool:
            if r.get("id") == receiver_id:
                return r.get("contact", receiver_id)
        return receiver_id
