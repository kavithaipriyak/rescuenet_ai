"""
api/routes/auth.py
==================
Authentication endpoints: register, login, token refresh, and /me.
Uses Member 1 schema from backend.models.member1_models.

Routes
------
POST /api/v1/auth/register     – Create a new user account
POST /api/v1/auth/login        – Log in and receive JWT tokens
POST /api/v1/auth/refresh      – Exchange refresh token for new access token
GET  /api/v1/auth/me           – Return the current authenticated user

POST /api/v1/auth/donate       – Authenticated end-to-end donation submission
                                 (orchestrates + persists workflow result)
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth.dependencies import CurrentUser, DonorUser
from backend.auth.security import AuthError, AuthService
from backend.database.session import get_db, DBSession
from backend.dependencies.agents import AgentServiceDep
from backend.events.event_bus import EventBus
from backend.events.events import BaseEvent
from backend.models.member1_models import User, UserRole
from backend.orchestrator.context import DonationContext
from backend.orchestrator.donation_orchestrator import DonationOrchestrator
from backend.repositories.user_repository import UserRepository
from backend.schemas.food import ErrorResponse
from backend.services.persistence_service import PersistenceService

logger = logging.getLogger("rescuenet.api.routes.auth")

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    responses={
        401: {"description": "Unauthorized", "model": ErrorResponse},
        422: {"description": "Validation Error", "model": ErrorResponse},
    },
)


# ---------------------------------------------------------------------------
# Auth request / response schemas
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150, examples=["Alice Smith"])
    email: EmailStr = Field(..., examples=["alice@example.com"])
    password: str = Field(..., min_length=8, max_length=128, examples=["Str0ng!Pass"])
    role: UserRole = Field(default=UserRole.DONOR, examples=["DONOR"])

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v


class UserOut(BaseModel):
    id: str
    full_name: str
    email: str
    role: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., description="Valid JWT refresh token")


# ---------------------------------------------------------------------------
# Donation submission schemas (auth-gated, with persistence)
# ---------------------------------------------------------------------------


class ReceiverIn(BaseModel):
    id: str
    name: str = ""
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    capacity_kg: float = Field(..., ge=0)
    urgency_level: int = Field(..., ge=1, le=10)
    contact: str = ""
    accepted_food_types: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DonationSubmitRequest(BaseModel):
    """Authenticated donation submission that orchestrates + persists."""

    food_description: str = Field(..., min_length=3, max_length=1_000)
    storage_condition: Literal["ambient", "refrigerated", "frozen"] = "ambient"
    quantity_kg: Optional[float] = Field(None, ge=0.1)
    donor_reported_expiry: Optional[datetime] = None
    donor_lat: float = Field(..., ge=-90, le=90)
    donor_lon: float = Field(..., ge=-180, le=180)
    donor_contact: str = Field(..., description="Donor contact for notification")
    notification_channel: Literal["email", "sms", "push"] = "email"
    receivers: List[ReceiverIn] = Field(..., min_length=1)

    model_config = {
        "json_schema_extra": {
            "example": {
                "food_description": "Fresh apples, 10 kg",
                "storage_condition": "refrigerated",
                "quantity_kg": 10.0,
                "donor_lat": 12.97,
                "donor_lon": 77.59,
                "donor_contact": "donor@example.com",
                "notification_channel": "email",
                "receivers": [{
                    "id": "shelter-1", "name": "City Shelter",
                    "lat": 12.98, "lon": 77.60,
                    "capacity_kg": 20.0, "urgency_level": 8,
                    "contact": "shelter@example.com"
                }]
            }
        }
    }


class WorkflowStepOut(BaseModel):
    step_name: str
    status: str
    duration_ms: float
    error: Optional[str] = None


class DonationSubmitResponse(BaseModel):
    donation_id: str
    db_record_id: str
    workflow_status: str
    processing_time_ms: float
    food_type: Optional[str] = None
    safe: Optional[bool] = None
    best_receiver_id: Optional[str] = None
    best_receiver_name: Optional[str] = None
    match_score: Optional[float] = None
    receiver_notification_status: Optional[str] = None
    donor_notification_status: Optional[str] = None
    execution_history: List[WorkflowStepOut] = Field(default_factory=list)
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
async def register(body: RegisterRequest, db: DBSession) -> TokenResponse:
    """Create an account and receive JWT tokens immediately."""
    repo = UserRepository(db)
    auth_svc = AuthService(repo)
    try:
        user = await auth_svc.register(
            name=body.name,
            email=body.email,
            password=body.password,
            role=body.role,
        )
        await db.commit()
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    tokens = auth_svc.issue_tokens(user)
    return TokenResponse(
        **tokens,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Login and receive JWT tokens",
)
async def login(
    form: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate with email + password and receive access + refresh tokens."""
    repo = UserRepository(db)
    auth_svc = AuthService(repo)
    try:
        user = await auth_svc.authenticate(email=form.username, password=form.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    tokens = auth_svc.issue_tokens(user)
    return TokenResponse(**tokens, user=UserOut.model_validate(user))


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh access token",
)
async def refresh_token(body: RefreshRequest, db: DBSession) -> TokenResponse:
    """Exchange a refresh token for a new access + refresh token pair."""
    repo = UserRepository(db)
    auth_svc = AuthService(repo)
    try:
        tokens = await auth_svc.refresh(body.refresh_token)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    from backend.auth.jwt import decode_token
    payload = decode_token(tokens["access_token"], expected_type="access")
    user = await repo.get_active(payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return TokenResponse(**tokens, user=UserOut.model_validate(user))


@router.get(
    "/me",
    response_model=UserOut,
    summary="Get current authenticated user",
)
async def get_me(current_user: CurrentUser) -> UserOut:
    """Return the profile of the currently authenticated user."""
    return UserOut.model_validate(current_user)


# ---------------------------------------------------------------------------
# Authenticated donation submission (orchestrate + persist)
# ---------------------------------------------------------------------------


@router.post(
    "/donate",
    response_model=DonationSubmitResponse,
    summary="Submit a food donation (authenticated + persisted)",
    description=(
        "Requires a valid JWT access token. Runs the full orchestration pipeline "
        "(FoodAnalysis → Matching → Notification) and persists all results to the "
        "database. Returns the complete workflow result including the DB record ID."
    ),
)
async def submit_donation(
    body: DonationSubmitRequest,
    current_user: DonorUser,
    service: AgentServiceDep,
    db: DBSession,
    request: Request,
) -> DonationSubmitResponse:
    """
    Authenticated end-to-end donation: orchestrate agents + persist results.
    """
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    logger.info(
        "POST /auth/donate | req_id=%s user_id=%s food=%r",
        req_id,
        current_user.id,
        body.food_description[:60],
    )

    # Build EventBus with logging subscriber
    event_bus = EventBus()

    async def _log_event(event) -> None:
        logger.debug("EVENT %s | donation_id=%s", event.event_type, event.donation_id)

    event_bus.subscribe_handler(BaseEvent, _log_event)

    orchestrator = DonationOrchestrator(agent_service=service, event_bus=event_bus)

    receiver_pool = [r.model_dump() for r in body.receivers]

    ctx = DonationContext(
        donor_id=current_user.id,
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
    except Exception as exc:
        logger.exception("Orchestration error | req_id=%s", req_id)
        raise HTTPException(status_code=500, detail=f"Orchestration error: {exc}") from exc

    # Persist results
    try:
        persist_svc = PersistenceService(db)
        donation_record = await persist_svc.save_workflow_result(
            ctx, donor_user_id=current_user.id
        )
        await db.commit()
        logger.info("Workflow persisted | db_id=%s", donation_record.id)
    except Exception as exc:
        await db.rollback()
        logger.exception("Persistence error | req_id=%s donation_id=%s", req_id, ctx.donation_id)
        raise HTTPException(status_code=500, detail=f"Persistence error: {exc}") from exc

    # Build response
    history = [
        WorkflowStepOut(
            step_name=s.step_name,
            status=s.status,
            duration_ms=s.duration_ms,
            error=s.error,
        )
        for s in ctx.execution_history
    ]

    return DonationSubmitResponse(
        donation_id=ctx.donation_id,
        db_record_id=donation_record.id,
        workflow_status=ctx.workflow_status.value,
        processing_time_ms=ctx.total_duration_ms,
        food_type=ctx.analysis_result.food_type if ctx.analysis_result else None,
        safe=ctx.analysis_result.safe if ctx.analysis_result else None,
        best_receiver_id=ctx.matching_result.receiver_id if ctx.matching_result else None,
        best_receiver_name=ctx.matching_result.receiver_name if ctx.matching_result else None,
        match_score=ctx.matching_result.score if ctx.matching_result else None,
        receiver_notification_status=(
            ctx.receiver_notification.status if ctx.receiver_notification else None
        ),
        donor_notification_status=(
            ctx.donor_notification.status if ctx.donor_notification else None
        ),
        execution_history=history,
        error=ctx.error,
    )
