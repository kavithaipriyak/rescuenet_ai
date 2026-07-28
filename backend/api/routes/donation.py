"""
api/routes/donation.py
======================
FastAPI router for the end-to-end donation processing endpoint.

Endpoint
--------
POST /api/v1/donation/process

Accepts a full donation request (food info + receiver pool + donor contact),
runs the DonationOrchestrator pipeline, and returns the complete workflow
result including analysis, best receiver, notifications, execution history,
and total processing time.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from backend.dependencies.agents import AgentServiceDep
from backend.events.event_bus import EventBus
from backend.orchestrator.context import DonationContext, WorkflowStatus
from backend.orchestrator.donation_orchestrator import DonationOrchestrator
from backend.orchestrator.workflow import WorkflowEngine
from backend.schemas.food import ErrorResponse

logger = logging.getLogger("rescuenet.api.routes.donation")

router = APIRouter(
    prefix="/donation",
    tags=["Donation Orchestration"],
    responses={
        422: {"description": "Validation Error", "model": ErrorResponse},
        500: {"description": "Internal Server Error", "model": ErrorResponse},
    },
)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class ReceiverWithContact(BaseModel):
    """
    Candidate receiver enriched with a contact field for notification.
    All fields mirror the existing ReceiverRequest schema plus 'contact'.
    """

    id: str = Field(..., description="Unique receiver identifier", examples=["shelter-42"])
    name: str = Field(default="", description="Human-readable receiver name")
    lat: float = Field(..., ge=-90, le=90, description="Receiver latitude")
    lon: float = Field(..., ge=-180, le=180, description="Receiver longitude")
    capacity_kg: float = Field(..., ge=0, description="Max donation weight accepted right now")
    urgency_level: int = Field(..., ge=1, le=10, description="Self-reported urgency 1-10")
    contact: str = Field(
        default="",
        description="Receiver contact for notification (email / phone / device token)",
    )
    accepted_food_types: List[str] = Field(
        default_factory=list,
        description="Accepted food type whitelist. Empty = accepts all.",
    )
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DonationProcessRequest(BaseModel):
    """
    POST /donation/process request body.

    Bundles food donation information, donor location & contact, and the pool
    of candidate receivers into a single request that drives the full
    orchestration pipeline.
    """

    donor_id: str = Field(..., description="Internal donor identifier", examples=["donor-123"])
    donor_contact: str = Field(
        ...,
        description="Donor contact for notification (email / phone / device token)",
        examples=["donor@example.com"],
    )
    notification_channel: Literal["email", "sms", "push"] = Field(
        default="email",
        description="Channel used for all notifications in this workflow",
    )
    food_description: str = Field(
        ...,
        min_length=3,
        max_length=1_000,
        description="Free-text description of the donated food item",
        examples=["Fresh apples, purchased this morning"],
    )
    storage_condition: Literal["ambient", "refrigerated", "frozen"] = Field(
        default="ambient",
        description="Current storage method",
    )
    quantity_kg: Optional[float] = Field(
        default=None, ge=0.1, description="Approximate donation weight in kg"
    )
    donor_reported_expiry: Optional[datetime] = Field(
        default=None,
        description="Optional donor-supplied best-before / expiry date (UTC ISO-8601)",
    )
    donor_lat: float = Field(..., ge=-90, le=90, description="Donor GPS latitude")
    donor_lon: float = Field(..., ge=-180, le=180, description="Donor GPS longitude")
    receivers: List[ReceiverWithContact] = Field(
        ...,
        min_length=1,
        description="Pool of candidate receivers to rank (minimum 1)",
    )
    max_distance_km: float = Field(
        default=50.0, gt=0, description="Distance cutoff for receiver matching"
    )

    @field_validator("donor_contact")
    @classmethod
    def contact_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("donor_contact must not be blank")
        return v.strip()

    model_config = {
        "json_schema_extra": {
            "example": {
                "donor_id": "donor-123",
                "donor_contact": "donor@example.com",
                "notification_channel": "email",
                "food_description": "Fresh apples, purchased this morning",
                "storage_condition": "refrigerated",
                "quantity_kg": 10.0,
                "donor_lat": 12.97,
                "donor_lon": 77.59,
                "receivers": [
                    {
                        "id": "shelter-42",
                        "name": "City Shelter",
                        "lat": 12.98,
                        "lon": 77.60,
                        "capacity_kg": 20.0,
                        "urgency_level": 8,
                        "contact": "shelter@example.com",
                    }
                ],
            }
        }
    }


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class ExecutionStepOut(BaseModel):
    """A single step in the workflow execution history."""

    step_name: str
    status: str
    duration_ms: float
    details: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class FoodAnalysisOut(BaseModel):
    food_type: str
    expiry_hours: float
    freshness: float
    confidence: float
    safe: bool
    analysis_notes: str = ""


class BestReceiverOut(BaseModel):
    receiver_id: str
    receiver_name: str = ""
    score: float
    distance_km: float
    estimated_pickup: str
    can_accept_food_type: bool = True


class NotificationOut(BaseModel):
    notification_id: str
    channel: str
    recipient_id: str
    recipient_type: str
    status: str
    error: Optional[str] = None


class DonationProcessResponse(BaseModel):
    """
    POST /donation/process response body.

    Contains the full workflow result: analysis, best receiver, notifications,
    execution history, and processing metadata.
    """

    donation_id: str = Field(..., description="Unique workflow run identifier")
    workflow_status: str = Field(..., description="Final workflow status")
    processing_time_ms: float = Field(..., description="Total wall-clock time in ms")
    steps_executed: int = Field(..., description="Number of pipeline steps that ran")
    analysis: Optional[FoodAnalysisOut] = Field(
        default=None, description="Food analysis result"
    )
    best_receiver: Optional[BestReceiverOut] = Field(
        default=None, description="Top-ranked receiver (null when matching failed or skipped)"
    )
    receiver_notification: Optional[NotificationOut] = Field(
        default=None, description="Notification delivery receipt for the receiver"
    )
    donor_notification: Optional[NotificationOut] = Field(
        default=None, description="Notification delivery receipt for the donor"
    )
    execution_history: List[ExecutionStepOut] = Field(
        default_factory=list, description="Ordered list of pipeline step records"
    )
    error: Optional[str] = Field(
        default=None, description="Error message when workflow_status is FAILED"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "donation_id": "d1a2b3c4-...",
                "workflow_status": "COMPLETED",
                "processing_time_ms": 42.5,
                "steps_executed": 4,
                "analysis": {
                    "food_type": "Fruit - Apple",
                    "expiry_hours": 216.0,
                    "freshness": 57.0,
                    "confidence": 77.0,
                    "safe": True,
                },
                "best_receiver": {
                    "receiver_id": "shelter-42",
                    "receiver_name": "City Shelter",
                    "score": 0.8759,
                    "distance_km": 1.553,
                    "estimated_pickup": "2026-07-28T12:30:00Z",
                },
            }
        }
    }


# ---------------------------------------------------------------------------
# Helper: build response from context
# ---------------------------------------------------------------------------


def _context_to_response(ctx: DonationContext) -> DonationProcessResponse:
    """Translate a finalised DonationContext into the API response model."""

    analysis_out: Optional[FoodAnalysisOut] = None
    if ctx.analysis_result:
        a = ctx.analysis_result
        analysis_out = FoodAnalysisOut(
            food_type=a.food_type,
            expiry_hours=a.expiry_hours,
            freshness=a.freshness,
            confidence=a.confidence,
            safe=a.safe,
            analysis_notes=a.analysis_notes,
        )

    receiver_out: Optional[BestReceiverOut] = None
    if ctx.matching_result:
        m = ctx.matching_result
        receiver_out = BestReceiverOut(
            receiver_id=m.receiver_id,
            receiver_name=m.receiver_name,
            score=m.score,
            distance_km=m.distance_km,
            estimated_pickup=m.estimated_pickup,
            can_accept_food_type=m.can_accept_food_type,
        )

    def _notif(snap, rtype):
        if not snap:
            return None
        return NotificationOut(
            notification_id=snap.notification_id,
            channel=snap.channel,
            recipient_id=snap.recipient_id,
            recipient_type=rtype,
            status=snap.status,
            error=snap.error,
        )

    history = [
        ExecutionStepOut(
            step_name=s.step_name,
            status=s.status,
            duration_ms=s.duration_ms,
            details=s.details,
            error=s.error,
            started_at=s.started_at.isoformat() if s.started_at else None,
            completed_at=s.completed_at.isoformat() if s.completed_at else None,
        )
        for s in ctx.execution_history
    ]

    return DonationProcessResponse(
        donation_id=ctx.donation_id,
        workflow_status=ctx.workflow_status.value,
        processing_time_ms=ctx.total_duration_ms,
        steps_executed=ctx.steps_executed,
        analysis=analysis_out,
        best_receiver=receiver_out,
        receiver_notification=_notif(ctx.receiver_notification, "receiver"),
        donor_notification=_notif(ctx.donor_notification, "donor"),
        execution_history=history,
        error=ctx.error,
    )


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------


@router.post(
    "/process",
    response_model=DonationProcessResponse,
    status_code=status.HTTP_200_OK,
    summary="Process a food donation end-to-end",
    description=(
        "Runs the full multi-agent orchestration pipeline for a single food donation:\n\n"
        "1. **FoodAnalysisAgent** – classifies the food and checks safety\n"
        "2. **MatchingAgent** – ranks candidate receivers\n"
        "3. **NotificationAgent** – notifies the best receiver and the donor\n\n"
        "Returns the complete workflow result including analysis, best receiver, "
        "notifications, execution history, and processing time."
    ),
    responses={
        200: {"description": "Workflow result (COMPLETED or FAILED)", "model": DonationProcessResponse},
        400: {"description": "Invalid request body", "model": ErrorResponse},
        500: {"description": "Orchestration error", "model": ErrorResponse},
    },
)
async def process_donation(
    body: DonationProcessRequest,
    service: AgentServiceDep,
    request: Request,
) -> DonationProcessResponse:
    """
    Process a food donation through the multi-agent pipeline.

    The orchestrator runs FoodAnalysis -> Matching -> Notification in sequence.
    The response is always returned (even on FAILED) so the caller can inspect
    the execution history and debug what went wrong.

    Args:
        body:    DonationProcessRequest with all donation and receiver data.
        service: Injected AgentService (used inside the orchestrator).
        request: FastAPI Request (for request-ID logging).

    Returns:
        DonationProcessResponse with the full workflow result.
    """
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))

    logger.info(
        "POST /donation/process | req_id=%s donor_id=%s receivers=%d",
        req_id,
        body.donor_id,
        len(body.receivers),
    )

    # Build the event bus and orchestrator for this request.
    # Both are lightweight and re-created per request so that each
    # workflow gets a clean, isolated event log.
    event_bus = EventBus()

    # Wire up a simple logging subscriber for every event type
    async def _log_event(event) -> None:
        logger.debug(
            "EVENT %s | donation_id=%s",
            event.event_type,
            event.donation_id,
        )

    from backend.events.events import BaseEvent
    event_bus.subscribe_handler(BaseEvent, _log_event)

    orchestrator = DonationOrchestrator(
        agent_service=service,
        event_bus=event_bus,
    )

    # Build receiver pool as plain dicts (context stores them as-is)
    receiver_pool = [r.model_dump() for r in body.receivers]

    ctx = DonationContext(
        donor_id=body.donor_id,
        food_description=body.food_description,
        storage_condition=body.storage_condition,
        quantity_kg=body.quantity_kg,
        donor_reported_expiry=body.donor_reported_expiry,
        donor_lat=body.donor_lat,
        donor_lon=body.donor_lon,
        donor_contact=body.donor_contact,
        notification_channel=body.notification_channel,
        receiver_pool=receiver_pool,
    )

    try:
        ctx = await orchestrator.process(ctx)
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "POST /donation/process | req_id=%s unhandled error",
            req_id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Orchestration error: {exc}",
        ) from exc

    response = _context_to_response(ctx)

    logger.info(
        "POST /donation/process | req_id=%s donation_id=%s status=%s duration_ms=%.1f",
        req_id,
        ctx.donation_id,
        response.workflow_status,
        response.processing_time_ms,
    )

    return response
