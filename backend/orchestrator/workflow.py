"""
orchestrator/workflow.py
========================
WorkflowEngine – tracks and enforces state transitions for a
DonationContext across the orchestration pipeline.

Valid transitions
-----------------
CREATED    -> ANALYZING
ANALYZING  -> MATCHING | FAILED
MATCHING   -> NOTIFYING | FAILED
NOTIFYING  -> COMPLETED | FAILED

Any attempt to transition to a state not reachable from the current one
raises WorkflowTransitionError so bugs in orchestration logic surface
immediately rather than silently corrupting context state.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, FrozenSet, Set

from backend.orchestrator.context import DonationContext, WorkflowStatus

logger = logging.getLogger("rescuenet.orchestrator.workflow")


# ---------------------------------------------------------------------------
# Exception
# ---------------------------------------------------------------------------


class WorkflowTransitionError(RuntimeError):
    """
    Raised when an invalid state transition is attempted.

    Attributes:
        from_status: The status before the attempted transition.
        to_status:   The target status that was rejected.
        donation_id: Donation this context belongs to.
    """

    def __init__(
        self,
        from_status: WorkflowStatus,
        to_status: WorkflowStatus,
        donation_id: str = "",
    ) -> None:
        super().__init__(
            f"Invalid transition {from_status} -> {to_status} "
            f"for donation {donation_id!r}"
        )
        self.from_status = from_status
        self.to_status = to_status
        self.donation_id = donation_id


# ---------------------------------------------------------------------------
# Allowed transitions graph
# ---------------------------------------------------------------------------

_TRANSITIONS: Dict[WorkflowStatus, FrozenSet[WorkflowStatus]] = {
    WorkflowStatus.CREATED: frozenset({WorkflowStatus.ANALYZING}),
    WorkflowStatus.ANALYZING: frozenset(
        {WorkflowStatus.MATCHING, WorkflowStatus.FAILED}
    ),
    WorkflowStatus.MATCHING: frozenset(
        {WorkflowStatus.NOTIFYING, WorkflowStatus.FAILED}
    ),
    WorkflowStatus.NOTIFYING: frozenset(
        {WorkflowStatus.COMPLETED, WorkflowStatus.FAILED}
    ),
    WorkflowStatus.COMPLETED: frozenset(),   # terminal
    WorkflowStatus.FAILED: frozenset(),      # terminal
}


# ---------------------------------------------------------------------------
# WorkflowEngine
# ---------------------------------------------------------------------------


class WorkflowEngine:
    """
    Validates and applies state transitions for a DonationContext.

    The engine is stateless; state lives entirely on the DonationContext it
    operates on.  A single engine instance can be shared across many
    concurrent workflows.

    Usage::

        engine = WorkflowEngine()
        engine.transition(ctx, WorkflowStatus.ANALYZING)
        # ... run food analysis ...
        engine.transition(ctx, WorkflowStatus.MATCHING)
    """

    def transition(
        self,
        ctx: DonationContext,
        target: WorkflowStatus,
    ) -> None:
        """
        Apply a state transition to the context.

        Updates ``ctx.workflow_status`` and logs the transition.

        Args:
            ctx:    The DonationContext to transition.
            target: The desired next WorkflowStatus.

        Raises:
            WorkflowTransitionError: When the transition is not permitted.
        """
        allowed: FrozenSet[WorkflowStatus] = _TRANSITIONS.get(
            ctx.workflow_status, frozenset()
        )

        if target not in allowed:
            raise WorkflowTransitionError(
                from_status=ctx.workflow_status,
                to_status=target,
                donation_id=ctx.donation_id,
            )

        logger.info(
            "Workflow transition | donation_id=%s %s -> %s",
            ctx.donation_id,
            ctx.workflow_status.value,
            target.value,
        )
        ctx.workflow_status = target

    def fail(self, ctx: DonationContext, reason: str) -> None:
        """
        Convenience method that transitions to FAILED and records the error.

        Bypasses the normal transition guard because FAILED is reachable
        from ANALYZING, MATCHING, and NOTIFYING — but the guard still logs
        clearly.

        Args:
            ctx:    The DonationContext to mark as failed.
            reason: Human-readable failure description.
        """
        logger.error(
            "Workflow FAILED | donation_id=%s reason=%s",
            ctx.donation_id,
            reason,
        )
        ctx.mark_failed(reason)

    def can_transition(
        self, ctx: DonationContext, target: WorkflowStatus
    ) -> bool:
        """
        Return True when transitioning to *target* is currently allowed.

        Args:
            ctx:    The DonationContext to check.
            target: The desired next WorkflowStatus.

        Returns:
            True when the transition is permitted by the graph.
        """
        return target in _TRANSITIONS.get(ctx.workflow_status, frozenset())

    @staticmethod
    def allowed_next(ctx: DonationContext) -> Set[WorkflowStatus]:
        """
        Return the set of statuses reachable from the context's current state.

        Args:
            ctx: The DonationContext to inspect.

        Returns:
            Set of allowed next WorkflowStatus values (may be empty for
            terminal states).
        """
        return set(_TRANSITIONS.get(ctx.workflow_status, frozenset()))
