"""
schemas/matching.py
===================
Pydantic v2 request and response models for the receiver-matching endpoint.

These are API-layer contracts; the service layer translates between these
and the agent-layer models (MatchingInput / MatchResult / Receiver).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator
import math


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class ReceiverRequest(BaseModel):
    """A single candidate receiver supplied in the match request."""

    id: str = Field(..., description="Unique receiver identifier", examples=["shelter-42"])
    name: str = Field(default="", description="Human-readable receiver name", examples=["City Shelter"])
    lat: float = Field(..., ge=-90, le=90, description="Receiver latitude", examples=[12.98])
    lon: float = Field(..., ge=-180, le=180, description="Receiver longitude", examples=[77.60])
    capacity_kg: float = Field(
        ..., ge=0, description="Maximum donation weight the receiver can handle right now", examples=[20.0]
    )
    urgency_level: int = Field(
        ..., ge=1, le=10, description="Self-reported urgency 1 (low) – 10 (critical)", examples=[8]
    )
    accepted_food_types: List[str] = Field(
        default_factory=list,
        description="Whitelisted food type strings. Empty list means 'accepts all'.",
        examples=[["Fruit - Apple", "Bakery"]],
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary extra receiver data"
    )


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class MatchRequest(BaseModel):
    """
    POST /agents/match request body.

    Describes a food donation and the pool of candidate receivers to rank.
    """

    donation_kg: float = Field(
        ..., gt=0, description="Available donation weight in kg", examples=[10.0]
    )
    donor_lat: float = Field(..., ge=-90, le=90, description="Donor latitude", examples=[12.97])
    donor_lon: float = Field(..., ge=-180, le=180, description="Donor longitude", examples=[77.59])
    food_type: str = Field(
        default="Unknown",
        description="Classified food type (ideally from /analyze-food first)",
        examples=["Fruit - Apple"],
    )
    expiry_hours: float = Field(
        ..., ge=0, description="Remaining shelf-life in hours", examples=[48.0]
    )
    receivers: List[ReceiverRequest] = Field(
        ..., min_length=1, description="Candidate receivers to rank (minimum 1)"
    )
    max_distance_km: float = Field(
        default=50.0, gt=0, description="Hard distance cutoff in km", examples=[50.0]
    )
    top_n: int = Field(
        default=5, ge=1, description="Maximum number of ranked results to return", examples=[5]
    )
    score_weights: Dict[str, float] = Field(
        default_factory=lambda: {"distance": 0.4, "capacity": 0.3, "urgency": 0.3},
        description=(
            "Relative weights for the three scoring dimensions. "
            "Keys: 'distance', 'capacity', 'urgency'. Must sum to 1.0."
        ),
    )

    @field_validator("score_weights")
    @classmethod
    def weights_must_sum_to_one(cls, v: Dict[str, float]) -> Dict[str, float]:
        total = sum(v.values())
        if not math.isclose(total, 1.0, abs_tol=0.01):
            raise ValueError(f"score_weights must sum to 1.0, got {total:.4f}")
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "donation_kg": 10.0,
                "donor_lat": 12.97,
                "donor_lon": 77.59,
                "food_type": "Fruit - Apple",
                "expiry_hours": 48.0,
                "receivers": [
                    {
                        "id": "shelter-42",
                        "name": "City Shelter",
                        "lat": 12.98,
                        "lon": 77.60,
                        "capacity_kg": 20.0,
                        "urgency_level": 8,
                    }
                ],
            }
        }
    }


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class MatchResultItem(BaseModel):
    """A single ranked receiver in the match response."""

    receiver_id: str = Field(..., description="Receiver identifier", examples=["shelter-42"])
    receiver_name: str = Field(default="", description="Receiver name", examples=["City Shelter"])
    score: float = Field(
        ..., ge=0, le=1, description="Composite match score 0-1 (higher = better)", examples=[0.88]
    )
    distance_km: float = Field(
        ..., ge=0, description="Great-circle distance from donor in km", examples=[1.55]
    )
    estimated_pickup: str = Field(
        ...,
        description="ISO-8601 UTC timestamp for estimated earliest pick-up",
        examples=["2026-07-28T12:30:00Z"],
    )
    distance_score: float = Field(..., ge=0, le=1, description="Distance sub-score")
    capacity_score: float = Field(..., ge=0, le=1, description="Capacity sub-score")
    urgency_score: float = Field(..., ge=0, le=1, description="Urgency sub-score")
    can_accept_food_type: bool = Field(
        default=True, description="False when the food type is not on the receiver whitelist"
    )


class MatchResponse(BaseModel):
    """
    POST /agents/match success response body.

    Returns a ranked list of receivers matching the canonical shape::

        [
            {
                "receiver_id": "shelter-42",
                "score": 0.88,
                "distance": 1.55,
                "estimated_pickup": "2026-07-28T12:30:00Z"
            }
        ]
    """

    matches: List[MatchResultItem] = Field(
        ..., description="Ranked list of receivers, best match first"
    )
    total_candidates: int = Field(
        ..., ge=0, description="Total number of receivers evaluated before filtering"
    )
    filtered_count: int = Field(
        ..., ge=0, description="Number of receivers excluded by distance or food-type filter"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "matches": [
                    {
                        "receiver_id": "shelter-42",
                        "receiver_name": "City Shelter",
                        "score": 0.8759,
                        "distance_km": 1.553,
                        "estimated_pickup": "2026-07-28T12:30:00Z",
                        "distance_score": 0.97,
                        "capacity_score": 0.85,
                        "urgency_score": 0.78,
                        "can_accept_food_type": True,
                    }
                ],
                "total_candidates": 1,
                "filtered_count": 0,
            }
        }
    }
