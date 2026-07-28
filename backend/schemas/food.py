"""
schemas/food.py
===============
Pydantic v2 request and response models for the food-analysis endpoint.

These schemas are intentionally separate from the agent-layer models
(``FoodAnalysisInput`` / ``FoodAnalysisOutput``) so that the public API
contract can evolve independently from internal agent implementation details.

The service layer maps between these API schemas and agent models.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class FoodAnalysisRequest(BaseModel):
    """
    POST /agents/analyze-food request body.

    All fields mirror the FoodAnalysisAgent input but are documented from
    an API consumer perspective.
    """

    description: str = Field(
        ...,
        min_length=3,
        max_length=1_000,
        examples=["Fresh apples, purchased this morning"],
        description="Free-text description of the food item to analyse",
    )
    storage_condition: str = Field(
        default="ambient",
        examples=["refrigerated"],
        description="Current storage method: 'ambient' | 'refrigerated' | 'frozen'",
    )
    donor_reported_expiry: Optional[datetime] = Field(
        default=None,
        examples=["2026-07-30T00:00:00Z"],
        description="Optional ISO-8601 UTC best-before / expiry date supplied by the donor",
    )
    quantity_kg: Optional[float] = Field(
        default=None,
        ge=0.0,
        examples=[5.0],
        description="Approximate weight of the donation in kilograms",
    )
    image_metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Optional image-analysis features extracted client-side "
            "(e.g. colour histogram, freshness_hint 0-100)"
        ),
    )

    @field_validator("storage_condition")
    @classmethod
    def validate_storage(cls, v: str) -> str:
        allowed = {"ambient", "refrigerated", "frozen"}
        v = v.lower().strip()
        if v not in allowed:
            raise ValueError(f"storage_condition must be one of {sorted(allowed)}")
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "description": "Fresh apples, purchased this morning",
                "storage_condition": "refrigerated",
                "quantity_kg": 5.0,
            }
        }
    }


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class FoodAnalysisResponse(BaseModel):
    """
    POST /agents/analyze-food success response body.

    Matches the canonical JSON shape requested in the specification::

        {
            "food_type": "Fruit - Apple",
            "expiry_hours": 216.0,
            "freshness": 57.0,
            "confidence": 77.0,
            "safe": true
        }
    """

    food_type: str = Field(..., description="Classified food category", examples=["Fruit - Apple"])
    expiry_hours: float = Field(
        ..., ge=0, description="Estimated remaining shelf-life in hours", examples=[216.0]
    )
    freshness: float = Field(
        ..., ge=0, le=100, description="Freshness score 0-100", examples=[57.0]
    )
    confidence: float = Field(
        ..., ge=0, le=100, description="Assessment confidence 0-100", examples=[77.0]
    )
    safe: bool = Field(..., description="True when food is safe for redistribution")
    analysis_notes: str = Field(
        default="",
        description="Human-readable rationale for the safety decision",
    )
    analysed_at: Optional[datetime] = Field(
        default=None, description="UTC timestamp of the analysis"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "food_type": "Fruit - Apple",
                "expiry_hours": 216.0,
                "freshness": 57.0,
                "confidence": 77.0,
                "safe": True,
                "analysis_notes": "Food meets redistribution standards.",
            }
        }
    }


# ---------------------------------------------------------------------------
# Error envelope (re-used by other schemas too)
# ---------------------------------------------------------------------------


class ErrorResponse(BaseModel):
    """Standard error envelope returned on 4xx/5xx responses."""

    detail: str = Field(..., description="Human-readable error message")
    error_code: Optional[str] = Field(
        default=None, description="Machine-readable error code for clients"
    )
    request_id: Optional[str] = Field(
        default=None, description="Echoed X-Request-ID header value"
    )
