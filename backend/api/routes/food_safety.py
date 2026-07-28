"""
api/routes/food_safety.py
==========================
Food safety analysis endpoint (Member 1 schema).

Routes
------
POST /api/v1/food-safety           – Run food safety check on a donation
GET  /api/v1/food-safety/{id}      – Get safety analysis result for a donation
POST /api/v1/food-safety/analyze   – Ad-hoc analysis without a DB record
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.database.session import DBSession
from backend.dependencies.agents import AgentServiceDep
from backend.models.member1_models import FoodDonation, FoodDonationStatus
from backend.repositories.food_donation_repository import FoodDonationRepository
from backend.schemas.food import ErrorResponse, FoodAnalysisRequest

logger = logging.getLogger("rescuenet.api.routes.food_safety")

router = APIRouter(
    prefix="/food-safety",
    tags=["Food Safety"],
    responses={422: {"description": "Validation Error", "model": ErrorResponse}},
)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class FoodSafetyRequest(BaseModel):
    """
    Run food safety analysis for an existing FoodDonation record.
    Updates the record status based on the FoodAnalysisAgent results.
    """
    donation_id: str = Field(..., description="UUID of the FoodDonation to analyse")

    model_config = {
        "json_schema_extra": {"example": {"donation_id": "abc-123-..."}}
    }


class AdHocSafetyRequest(BaseModel):
    """Ad-hoc food safety analysis without a database record."""
    food_description: str = Field(..., min_length=3, max_length=1_000)
    storage_condition: Literal["ambient", "refrigerated", "frozen"] = "ambient"
    quantity_kg: Optional[float] = Field(None, ge=0.1)
    expires_at: Optional[datetime] = None


class FoodSafetyResult(BaseModel):
    donation_id: Optional[str] = None
    food_type: str
    freshness_score: float
    confidence_score: float
    expiry_hours_estimated: float
    is_safe: bool
    safety_rating: str
    safety_notes: str
    analysed_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=FoodSafetyResult,
    status_code=status.HTTP_200_OK,
    summary="Run food safety check on a donation",
    description=(
        "Invokes the FoodAnalysisAgent for an existing FoodDonation record. "
        "If the food is deemed safe, advances the donation status to AVAILABLE. "
        "If unsafe, sets status to CANCELLED."
    ),
)
async def run_food_safety_check(
    body: FoodSafetyRequest,
    db: DBSession,
    service: AgentServiceDep,
    request: Request,
) -> FoodSafetyResult:
    """
    Run FoodAnalysisAgent for a specific FoodDonation and persist the results.
    """
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    logger.info("POST /food-safety | req_id=%s donation_id=%s", req_id, body.donation_id)

    repo = FoodDonationRepository(db)
    donation = await repo.get(body.donation_id)
    if not donation:
        raise HTTPException(status_code=404, detail="Food donation not found")

    # Build description from food_name + description
    desc = donation.food_name
    if donation.description:
        desc = f"{donation.food_name}. {donation.description}"

    try:
        analysis = await service.analyze_food(
            FoodAnalysisRequest(
                description=desc,
                storage_condition="ambient",
                donor_reported_expiry=donation.expiry_time,
                quantity_kg=None,
            )
        )
    except Exception as exc:
        logger.exception("FoodAnalysisAgent failed | req_id=%s", req_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Food analysis agent error: {exc}",
        ) from exc

    # Determine safety rating string and advance status
    is_safe = bool(analysis.safe)
    safety_rating = "SAFE" if is_safe else "UNSAFE"
    new_status = FoodDonationStatus.AVAILABLE if is_safe else FoodDonationStatus.CANCELLED

    # Update food_type from analysis + advance status
    update_kwargs: dict = {"status": new_status}
    if analysis.food_type:
        update_kwargs["food_type"] = analysis.food_type
    donation = await repo.update(donation, **update_kwargs)
    await db.commit()

    logger.info(
        "Food safety check done | req_id=%s donation_id=%s rating=%s safe=%s",
        req_id, donation.id, safety_rating, is_safe,
    )

    return FoodSafetyResult(
        donation_id=donation.id,
        food_type=analysis.food_type,
        freshness_score=analysis.freshness,
        confidence_score=analysis.confidence,
        expiry_hours_estimated=analysis.expiry_hours,
        is_safe=is_safe,
        safety_rating=safety_rating,
        safety_notes=analysis.analysis_notes or "",
        analysed_at=analysis.analysed_at,
    )


@router.post(
    "/analyze",
    response_model=FoodSafetyResult,
    status_code=status.HTTP_200_OK,
    summary="Ad-hoc food safety analysis (no DB record required)",
    description=(
        "Run FoodAnalysisAgent on a free-text food description without creating "
        "a database record. Useful for quick verification before submission."
    ),
)
async def analyze_food_adhoc(
    body: AdHocSafetyRequest,
    service: AgentServiceDep,
    request: Request,
) -> FoodSafetyResult:
    """Ad-hoc food safety analysis without persisting anything."""
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    logger.info("POST /food-safety/analyze | req_id=%s", req_id)

    try:
        analysis = await service.analyze_food(
            FoodAnalysisRequest(
                description=body.food_description,
                storage_condition=body.storage_condition,
                donor_reported_expiry=body.expires_at,
                quantity_kg=body.quantity_kg,
            )
        )
    except Exception as exc:
        logger.exception("Ad-hoc analysis failed | req_id=%s", req_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Food analysis agent error: {exc}",
        ) from exc

    rating = "SAFE" if analysis.safe else "UNSAFE"

    return FoodSafetyResult(
        donation_id=None,
        food_type=analysis.food_type,
        freshness_score=analysis.freshness,
        confidence_score=analysis.confidence,
        expiry_hours_estimated=analysis.expiry_hours,
        is_safe=analysis.safe,
        safety_rating=rating,
        safety_notes=analysis.analysis_notes or "",
        analysed_at=analysis.analysed_at,
    )


@router.get(
    "/{donation_id}",
    response_model=FoodSafetyResult,
    summary="Get safety analysis result for a donation",
)
async def get_safety_result(donation_id: str, db: DBSession) -> FoodSafetyResult:
    """Return the current status and food_type for a FoodDonation as a safety result."""
    repo = FoodDonationRepository(db)
    donation = await repo.get(donation_id)
    if not donation:
        raise HTTPException(status_code=404, detail="Food donation not found")

    if donation.status == FoodDonationStatus.PENDING:
        raise HTTPException(
            status_code=404,
            detail="No safety analysis has been run for this donation yet",
        )

    is_safe = donation.status not in (
        FoodDonationStatus.CANCELLED,
        FoodDonationStatus.EXPIRED,
    )
    safety_rating = "SAFE" if is_safe else "UNSAFE"

    return FoodSafetyResult(
        donation_id=donation.id,
        food_type=donation.food_type or donation.food_name,
        freshness_score=0.0,
        confidence_score=0.0,
        expiry_hours_estimated=0.0,
        is_safe=is_safe,
        safety_rating=safety_rating,
        safety_notes="",
        analysed_at=None,
    )
