"""
api/routes/demand.py
====================
Demand prediction endpoint (Member 1 schema).

Routes
------
POST /api/v1/predict-demand        – Run demand prediction for a food donation
POST /api/v1/predict-demand/adhoc  – Ad-hoc demand prediction (no DB record)
"""
from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.database.session import DBSession
from backend.models.member1_models import AgentLog, FoodDonation
from backend.repositories.food_donation_repository import FoodDonationRepository
from backend.schemas.food import ErrorResponse

logger = logging.getLogger("rescuenet.api.routes.demand")

router = APIRouter(
    prefix="/predict-demand",
    tags=["Demand Prediction"],
    responses={422: {"description": "Validation Error", "model": ErrorResponse}},
)


# ---------------------------------------------------------------------------
# Demand Prediction Agent (rule-based heuristic, no external model required)
# ---------------------------------------------------------------------------


def _run_demand_prediction(
    food_type: str,
    quantity_str: str | None,
    city: str | None,
) -> dict:
    """
    Heuristic demand prediction model.

    Estimates meals, beneficiaries, demand score, and urgency based on:
    - food quantity and type (caloric density lookup)
    - city population proxy (simplified)

    Returns a dict of prediction outputs.
    """
    # Parse quantity_kg from quantity string if possible
    quantity_kg = 1.0
    if quantity_str:
        parts = quantity_str.split()
        try:
            quantity_kg = float(parts[0])
        except (ValueError, IndexError):
            quantity_kg = 1.0

    # Approximate calories per kg by category
    cal_per_kg = {
        "fruit": 500, "vegetable": 300, "grain": 3500, "bread": 2500,
        "dairy": 600, "meat": 2500, "fish": 1500, "cooked": 1200, "prepared": 1200,
    }
    category = "prepared"
    ft_lower = food_type.lower()
    for key in cal_per_kg:
        if key in ft_lower:
            category = key
            break

    total_kcal = quantity_kg * cal_per_kg[category]
    avg_meal_kcal = 500
    estimated_meals = max(1, int(total_kcal / avg_meal_kcal))
    estimated_beneficiaries = max(1, int(estimated_meals / 2))  # assume 2 meals/person

    # Demand score based on quantity
    demand_score = min(1.0, round(min(quantity_kg / 50, 1) * 0.8 + 0.2, 3))

    # Urgency: moderate by default
    urgency_score = 0.5

    # Confidence based on how well food_type matched
    confidence = 0.85 if category != "prepared" else 0.65

    # Recommended NGO count (1 per 50 meals, min 1)
    recommended_ngos = max(1, math.ceil(estimated_meals / 50))

    # Optimal pickup window based on urgency
    if urgency_score >= 0.8:
        pickup_window = "within 2 hours"
    elif urgency_score >= 0.5:
        pickup_window = "within 6 hours"
    else:
        pickup_window = "within 24 hours"

    return {
        "estimated_meals": estimated_meals,
        "estimated_beneficiaries": estimated_beneficiaries,
        "demand_score": demand_score,
        "urgency_score": urgency_score,
        "confidence": confidence,
        "recommended_ngos": recommended_ngos,
        "optimal_pickup_window": pickup_window,
        "prediction_notes": (
            f"Based on {quantity_kg} kg of {food_type} "
            f"({category} category, ~{cal_per_kg[category]} kcal/kg)."
        ),
    }


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class DemandPredictionRequest(BaseModel):
    """Run demand prediction for an existing FoodDonation."""
    donation_id: str = Field(..., description="UUID of the FoodDonation to predict demand for")
    city: Optional[str] = Field(None, description="City for area-level demand context")

    model_config = {
        "json_schema_extra": {
            "example": {"donation_id": "abc-123-...", "city": "Chennai"}
        }
    }


class AdHocDemandRequest(BaseModel):
    """Run demand prediction without a DB record."""
    food_type: str = Field(..., min_length=2, examples=["Vegetarian Rice"])
    quantity: Optional[str] = Field(None, examples=["5 kg"])
    city: Optional[str] = None


class DemandPredictionOut(BaseModel):
    donation_id: Optional[str] = None
    food_type: str
    quantity: Optional[str] = None
    city: Optional[str] = None
    estimated_meals: int
    estimated_beneficiaries: int
    demand_score: float
    urgency_score: float
    confidence: float
    recommended_ngos: int
    optimal_pickup_window: str
    prediction_notes: str
    predicted_at: datetime


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=DemandPredictionOut,
    status_code=status.HTTP_200_OK,
    summary="Run demand prediction for a food donation",
    description=(
        "Runs the Demand Prediction Agent for a specific FoodDonation record. "
        "Results are also logged in AgentLog for audit purposes."
    ),
)
async def predict_demand(
    body: DemandPredictionRequest,
    db: DBSession,
    request: Request,
) -> DemandPredictionOut:
    """
    Run demand prediction for a food donation and persist the result as AgentLog.
    """
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    logger.info("POST /predict-demand | req_id=%s donation_id=%s", req_id, body.donation_id)

    donation_repo = FoodDonationRepository(db)
    donation = await donation_repo.get(body.donation_id)
    if not donation:
        raise HTTPException(status_code=404, detail="Food donation not found")

    # Use new Member 1 schema fields
    food_type = donation.food_type or donation.food_name
    city = body.city or donation.location or ""

    try:
        prediction_data = _run_demand_prediction(
            food_type=food_type,
            quantity_str=donation.quantity,
            city=city,
        )
    except Exception as exc:
        logger.exception("Demand prediction failed | req_id=%s", req_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Demand prediction error: {exc}",
        ) from exc

    now = datetime.now(timezone.utc)

    # Persist as AgentLog
    log = AgentLog(
        agent_name="DemandPredictionAgent",
        action="predict_demand",
        input_data={
            "donation_id": donation.id,
            "food_type": food_type,
            "quantity": donation.quantity,
            "city": city,
        },
        output_data=prediction_data,
        status="SUCCESS",
    )
    db.add(log)
    await db.flush()
    await db.commit()

    logger.info(
        "Demand prediction logged | req_id=%s agent_log_id=%s meals=%s urgency=%.2f",
        req_id, log.id,
        prediction_data["estimated_meals"],
        prediction_data["urgency_score"],
    )

    return DemandPredictionOut(
        donation_id=donation.id,
        food_type=food_type,
        quantity=donation.quantity,
        city=city or None,
        predicted_at=now,
        **prediction_data,
    )


@router.post(
    "/adhoc",
    response_model=DemandPredictionOut,
    status_code=status.HTTP_200_OK,
    summary="Ad-hoc demand prediction (no DB record required)",
)
async def predict_demand_adhoc(
    body: AdHocDemandRequest,
    request: Request,
) -> DemandPredictionOut:
    """Ad-hoc demand prediction without creating or reading any DB record."""
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    logger.info("POST /predict-demand/adhoc | req_id=%s food_type=%r", req_id, body.food_type)

    try:
        prediction_data = _run_demand_prediction(
            food_type=body.food_type,
            quantity_str=body.quantity,
            city=body.city,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Demand prediction error: {exc}",
        ) from exc

    return DemandPredictionOut(
        donation_id=None,
        food_type=body.food_type,
        quantity=body.quantity,
        city=body.city,
        predicted_at=datetime.now(timezone.utc),
        **prediction_data,
    )
