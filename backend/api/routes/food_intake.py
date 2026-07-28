"""
api/routes/food_intake.py
==========================
Food donation intake endpoints (Member 1 schema).

Routes
------
POST /api/v1/donation        – Submit a new food donation (runs FoodAnalysisAgent + persists)
GET  /api/v1/donation/{id}   – Retrieve a food donation record by ID
GET  /api/v1/donation        – List food donations (with optional filters)
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.database.session import DBSession
from backend.dependencies.agents import AgentServiceDep
from backend.models.member1_models import FoodDonation, FoodDonationStatus
from backend.repositories.food_donation_repository import FoodDonationRepository
from backend.schemas.food import FoodAnalysisRequest
from backend.schemas.food import ErrorResponse

logger = logging.getLogger("rescuenet.api.routes.food_intake")

router = APIRouter(
    prefix="/donation",
    tags=["Food Intake"],
    responses={422: {"description": "Validation Error", "model": ErrorResponse}},
)


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class FoodDonationCreateRequest(BaseModel):
    """Submit a new food donation."""

    donor_id: Optional[str] = Field(None, description="Registered donor user ID (UUID)")
    food_name: str = Field(..., min_length=2, max_length=500, examples=["Dal Makhani"])
    description: Optional[str] = None
    quantity: Optional[str] = Field(
        None,
        max_length=100,
        description="Quantity as a free text string, e.g. '5 kg' or '20 servings'",
        examples=["5 kg"],
    )
    food_type: Optional[str] = Field(None, max_length=100, examples=["Vegetarian"])
    prepared_time: Optional[datetime] = None
    expiry_time: Optional[datetime] = None
    location: Optional[str] = Field(None, max_length=500, description="Pickup address")
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    # Trigger food safety analysis?
    run_safety_check: bool = Field(
        default=True, description="Automatically run FoodAnalysisAgent on submission"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "food_name": "Dal Makhani",
                "quantity": "5 kg",
                "food_type": "Vegetarian",
                "location": "123 Main Street, Bengaluru",
                "latitude": 12.97,
                "longitude": 77.59,
                "run_safety_check": True,
            }
        }
    }


class FoodDonationOut(BaseModel):
    id: str
    donor_id: Optional[str] = None
    food_name: str
    description: Optional[str] = None
    quantity: Optional[str] = None
    food_type: Optional[str] = None
    prepared_time: Optional[datetime] = None
    expiry_time: Optional[datetime] = None
    location: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Food donation routes
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=FoodDonationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a food donation",
    description=(
        "Submit a new food donation record. "
        "When `run_safety_check=true`, the FoodAnalysisAgent is automatically "
        "invoked and the food_type / status may be updated before returning."
    ),
)
async def create_food_donation(
    body: FoodDonationCreateRequest,
    db: DBSession,
    service: AgentServiceDep,
    request: Request,
) -> FoodDonationOut:
    """
    Create a food donation and optionally run a food safety analysis.

    Flow:
    1. Persist the FoodDonation record (PENDING status).
    2. If run_safety_check=True, call FoodAnalysisAgent via AgentService.
    3. On success, advance status to AVAILABLE.
    4. Return the complete record.
    """
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    logger.info(
        "POST /donation | req_id=%s food=%r qty=%s",
        req_id, body.food_name[:60], body.quantity,
    )

    food_repo = FoodDonationRepository(db)

    # 1. Persist base record
    donation = FoodDonation(
        donor_id=body.donor_id,
        food_name=body.food_name,
        description=body.description,
        quantity=body.quantity,
        food_type=body.food_type,
        prepared_time=body.prepared_time,
        expiry_time=body.expiry_time,
        location=body.location,
        latitude=body.latitude,
        longitude=body.longitude,
        status=FoodDonationStatus.PENDING,
    )
    donation = await food_repo.add(donation)
    await db.commit()
    logger.info("FoodDonation created | id=%s", donation.id)

    # 2. Food safety check via FoodAnalysisAgent
    if body.run_safety_check:
        try:
            description = body.food_name
            if body.description:
                description = f"{body.food_name}. {body.description}"

            analysis = await service.analyze_food(
                FoodAnalysisRequest(
                    description=description,
                    storage_condition="ambient",
                    donor_reported_expiry=body.expiry_time,
                    quantity_kg=None,
                )
            )

            # Update food_type from agent analysis and advance status
            update_kwargs: dict = {"status": FoodDonationStatus.AVAILABLE}
            if analysis.food_type:
                update_kwargs["food_type"] = analysis.food_type

            donation = await food_repo.update(donation, **update_kwargs)
            await db.commit()
            logger.info(
                "Safety check complete | id=%s safe=%s advanced to AVAILABLE",
                donation.id, analysis.safe,
            )
        except Exception as exc:
            logger.warning("Safety check failed | id=%s error=%s", donation.id, exc)
            # Do not fail the request — donation stays PENDING for manual review

    await db.refresh(donation)
    return FoodDonationOut.model_validate(donation)


@router.get(
    "/{donation_id}",
    response_model=FoodDonationOut,
    summary="Get a food donation by ID",
)
async def get_food_donation(donation_id: str, db: DBSession) -> FoodDonationOut:
    """Retrieve a specific food donation record by its UUID."""
    repo = FoodDonationRepository(db)
    donation = await repo.get(donation_id)
    if not donation:
        raise HTTPException(status_code=404, detail="Food donation not found")
    return FoodDonationOut.model_validate(donation)


@router.get(
    "",
    response_model=List[FoodDonationOut],
    summary="List food donations",
)
async def list_food_donations(
    db: DBSession,
    status_filter: Optional[str] = Query(None, alias="status"),
    donor_id: Optional[str] = Query(None, description="Filter by donor user ID"),
    limit: int = Query(50, ge=1, le=200),
) -> List[FoodDonationOut]:
    """List food donations with optional status and donor filters."""
    repo = FoodDonationRepository(db)

    if status_filter == "pending":
        donations = await repo.list_pending(limit=limit)
    elif status_filter == "available":
        donations = await repo.list_available(limit=limit)
    elif donor_id:
        donations = await repo.list_by_donor(donor_id, limit=limit)
    else:
        donations = await repo.list(limit=limit, order_by=FoodDonation.created_at.desc())

    return [FoodDonationOut.model_validate(d) for d in donations]
