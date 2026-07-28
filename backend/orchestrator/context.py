"""
orchestrator/context.py
=======================
DonationContext – shared mutable state that flows through the orchestration
pipeline, accumulating results from each agent stage.

Design notes
------------
- Uses Pydantic v2 for validation and serialisation.
- ``model_config = {"arbitrary_types_allowed": True}`` is NOT needed because
  all fields use standard Python / Pydantic types.
- The context is created at workflow start and mutated in-place as each
  agent stage completes; it is never shared across concurrent workflows.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Workflow status enum
# ---------------------------------------------------------------------------


class WorkflowStatus(str, Enum):
    """Ordered pipeline states for a single donation workflow."""

    CREATED = "CREATED"
    ANALYZING = "ANALYZING"
    MATCHING = "MATCHING"
    NOTIFYING = "NOTIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

    def is_terminal(self) -> bool:
        """Return True when no further transitions are possible."""
        return self in (WorkflowStatus.COMPLETED, WorkflowStatus.FAILED)


# ---------------------------------------------------------------------------
# Execution history entry
# ---------------------------------------------------------------------------


class ExecutionStep(BaseModel):
    """A single step recorded in the execution history."""

    step_name: str = Field(..., description="Name of the pipeline step")
    status: str = Field(..., description="'success' | 'skipped' | 'failed'")
    started_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    completed_at: Optional[datetime] = None
    duration_ms: float = Field(default=0.0, ge=0)
    details: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}


# ---------------------------------------------------------------------------
# Agent result snapshots (lightweight mirrors of the schema responses)
# ---------------------------------------------------------------------------


class FoodAnalysisSnapshot(BaseModel):
    """Captures the key FoodAnalysisAgent output fields in DonationContext."""

    food_type: str
    expiry_hours: float
    freshness: float
    confidence: float
    safe: bool
    analysis_notes: str = ""
    analysed_at: Optional[datetime] = None

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}


class MatchResultSnapshot(BaseModel):
    """Captures the top-ranked receiver from MatchingAgent output."""

    receiver_id: str
    receiver_name: str = ""
    score: float
    distance_km: float
    estimated_pickup: str
    receiver_contact: str = ""   # populated from the original request
    can_accept_food_type: bool = True


class NotificationSnapshot(BaseModel):
    """Captures a NotificationAgent delivery receipt."""

    notification_id: str
    channel: str
    recipient_id: str
    recipient_type: str   # 'receiver' | 'donor'
    status: str
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# DonationContext
# ---------------------------------------------------------------------------


class DonationContext(BaseModel):
    """
    Shared state container that passes through the orchestration pipeline.

    Created once per workflow run and progressively enriched as each agent
    stage completes.  Consumers (the orchestrator, event handlers, API
    serialisers) read from this object to build their outputs.

    Attributes:
        donation_id:          Unique ID for this workflow run.
        donor_id:             Internal donor identifier.
        food_description:     Raw text description of the donated food.
        storage_condition:    'ambient' | 'refrigerated' | 'frozen'.
        quantity_kg:          Approximate donation weight in kg.
        donor_lat / donor_lon: Donor GPS coordinates.
        donor_contact:        Donor contact detail for notification.
        notification_channel: 'email' | 'sms' | 'push'.
        receiver_pool:        Raw receiver data supplied by the caller.
        analysis_result:      Populated after ANALYZING stage.
        matching_result:      Populated after MATCHING stage.
        receiver_notification: Populated after NOTIFYING stage (receiver).
        donor_notification:    Populated after NOTIFYING stage (donor).
        workflow_status:      Current WorkflowStatus value.
        created_at:           UTC timestamp when the context was constructed.
        completed_at:         UTC timestamp when the workflow reached a terminal state.
        execution_history:    Ordered list of ExecutionStep records.
        error:                Set when workflow_status == FAILED.
    """

    donation_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique workflow run identifier",
    )
    donor_id: str = Field(..., description="Internal donor identifier")
    food_description: str = Field(..., description="Free-text food description")
    storage_condition: str = Field(default="ambient")
    quantity_kg: Optional[float] = Field(default=None, ge=0)
    donor_reported_expiry: Optional[datetime] = None
    donor_lat: float = Field(..., ge=-90, le=90)
    donor_lon: float = Field(..., ge=-180, le=180)
    donor_contact: str = Field(..., description="Donor contact for notification")
    notification_channel: str = Field(default="email")
    receiver_pool: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Raw receiver dicts from the API request",
    )

    # Agent outputs (populated progressively)
    analysis_result: Optional[FoodAnalysisSnapshot] = None
    matching_result: Optional[MatchResultSnapshot] = None
    receiver_notification: Optional[NotificationSnapshot] = None
    donor_notification: Optional[NotificationSnapshot] = None

    # Workflow tracking
    workflow_status: WorkflowStatus = WorkflowStatus.CREATED
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    completed_at: Optional[datetime] = None
    execution_history: List[ExecutionStep] = Field(default_factory=list)
    error: Optional[str] = None

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}

    # ------------------------------------------------------------------
    # Mutation helpers (called by orchestrator stages)
    # ------------------------------------------------------------------

    def record_step(
        self,
        step_name: str,
        status: str,
        started_at: datetime,
        details: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> None:
        """
        Append an ExecutionStep to the history.

        Args:
            step_name:  Human-readable stage name.
            status:     'success' | 'skipped' | 'failed'.
            started_at: When the step began.
            details:    Optional key/value payload recorded in history.
            error:      Error message when status is 'failed'.
        """
        now = datetime.now(timezone.utc)
        duration_ms = (now - started_at).total_seconds() * 1_000
        self.execution_history.append(
            ExecutionStep(
                step_name=step_name,
                status=status,
                started_at=started_at,
                completed_at=now,
                duration_ms=round(duration_ms, 2),
                details=details or {},
                error=error,
            )
        )

    def mark_failed(self, error: str) -> None:
        """Transition the workflow to FAILED and record the error message."""
        self.workflow_status = WorkflowStatus.FAILED
        self.error = error
        self.completed_at = datetime.now(timezone.utc)

    def mark_completed(self) -> None:
        """Transition the workflow to COMPLETED."""
        self.workflow_status = WorkflowStatus.COMPLETED
        self.completed_at = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Convenience properties
    # ------------------------------------------------------------------

    @property
    def total_duration_ms(self) -> float:
        """Wall-clock time from creation to completion in milliseconds."""
        end = self.completed_at or datetime.now(timezone.utc)
        return round((end - self.created_at).total_seconds() * 1_000, 2)

    @property
    def steps_executed(self) -> int:
        """Number of steps recorded in the execution history."""
        return len(self.execution_history)
