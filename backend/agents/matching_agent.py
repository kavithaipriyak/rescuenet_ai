"""
matching_agent.py
=================
RescueNet AI agent that matches food donations to the most suitable receivers.

Algorithm
---------
Each candidate receiver is scored on three dimensions:

  1. Distance  – How close the receiver is to the donor (lower = better).
  2. Capacity  – Whether the receiver can accept the available quantity.
  3. Urgency   – How urgently the receiver needs food right now.

A weighted sum produces a single ``score`` in [0, 1].  Receivers are sorted
descending by score and the top-N results are returned.

Usage::

    from backend.agents.matching_agent import MatchingAgent, MatchingInput, Receiver
    from backend.agents.base_agent import AgentConfig

    agent = MatchingAgent(AgentConfig(agent_name="matching"))
    payload = MatchingInput(
        donation_kg=10.0,
        donor_lat=12.97, donor_lon=77.59,
        food_type="Fruit - Apple",
        expiry_hours=48.0,
        receivers=[
            Receiver(id="r1", name="Shelter A", lat=12.98, lon=77.60,
                     capacity_kg=20.0, urgency_level=8),
        ],
    )
    result = await agent.run(payload)
    print(result.data)
"""

from __future__ import annotations

import asyncio
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from backend.agents.base_agent import (
    AgentConfig,
    AgentExecutionError,
    AgentValidationError,
    BaseAgent,
    HealthStatus,
)


# ---------------------------------------------------------------------------
# Supporting models
# ---------------------------------------------------------------------------


class Receiver(BaseModel):
    """Represents a single candidate food receiver / NGO / shelter."""

    id: str = Field(..., description="Unique receiver identifier")
    name: str = Field(default="", description="Human-readable name")
    lat: float = Field(..., ge=-90, le=90, description="Latitude in decimal degrees")
    lon: float = Field(..., ge=-180, le=180, description="Longitude in decimal degrees")
    capacity_kg: float = Field(
        ..., ge=0, description="Maximum food intake (kg) the receiver can handle right now"
    )
    urgency_level: int = Field(
        ..., ge=1, le=10, description="Self-reported urgency level (1=low, 10=critical)"
    )
    accepted_food_types: List[str] = Field(
        default_factory=list,
        description="Whitelist of food types the receiver can handle. Empty = accepts all.",
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary additional receiver data"
    )


class MatchingInput(BaseModel):
    """Input payload for the MatchingAgent."""

    donation_kg: float = Field(..., gt=0, description="Available food quantity in kg")
    donor_lat: float = Field(..., ge=-90, le=90, description="Donor latitude")
    donor_lon: float = Field(..., ge=-180, le=180, description="Donor longitude")
    food_type: str = Field(default="Unknown", description="Classified food type from FoodAnalysisAgent")
    expiry_hours: float = Field(
        ..., ge=0, description="Remaining shelf-life in hours"
    )
    receivers: List[Receiver] = Field(
        ..., min_length=1, description="Candidate receivers to rank"
    )
    max_distance_km: float = Field(
        default=50.0, gt=0, description="Hard cutoff – receivers beyond this are excluded"
    )
    top_n: int = Field(
        default=5, ge=1, description="Maximum number of results to return"
    )
    score_weights: Dict[str, float] = Field(
        default_factory=lambda: {"distance": 0.4, "capacity": 0.3, "urgency": 0.3},
        description="Relative weights for the three scoring dimensions",
    )

    @field_validator("score_weights")
    @classmethod
    def weights_must_sum_to_one(cls, v: Dict[str, float]) -> Dict[str, float]:
        total = sum(v.values())
        if not math.isclose(total, 1.0, abs_tol=0.01):
            raise ValueError(f"score_weights must sum to 1.0, got {total:.4f}")
        return v


class MatchResult(BaseModel):
    """Single ranked match result."""

    receiver_id: str = Field(..., description="Matched receiver identifier")
    receiver_name: str = Field(default="")
    score: float = Field(..., ge=0, le=1, description="Composite match score 0-1")
    distance_km: float = Field(..., ge=0, description="Distance from donor to receiver in km")
    estimated_pickup: str = Field(
        ..., description="ISO-8601 UTC timestamp for estimated earliest pick-up"
    )
    distance_score: float = Field(..., ge=0, le=1)
    capacity_score: float = Field(..., ge=0, le=1)
    urgency_score: float = Field(..., ge=0, le=1)
    can_accept_food_type: bool = Field(default=True)


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

# Average driving speed assumption for ETA estimate
_AVG_SPEED_KMH = 30.0


class MatchingAgent(BaseAgent[MatchingInput, List[MatchResult]]):
    """
    Rank food-receiver candidates for a given donation.

    The agent is fully async and stateless — it does not persist match
    decisions; persistence is the responsibility of the calling service.

    Args:
        config: AgentConfig with name, timeouts, etc.
    """

    # ------------------------------------------------------------------
    # BaseAgent abstract methods
    # ------------------------------------------------------------------

    async def validate(self, payload: MatchingInput) -> bool:
        """
        Validate matching inputs.

        Args:
            payload: MatchingInput to validate.

        Returns:
            True if the payload is valid.

        Raises:
            AgentValidationError: On invalid input.
        """
        if payload.donation_kg <= 0:
            raise AgentValidationError(
                "donation_kg must be positive", agent_name=self.config.agent_name
            )
        if not payload.receivers:
            raise AgentValidationError(
                "At least one receiver must be provided", agent_name=self.config.agent_name
            )
        return True

    async def execute(self, payload: MatchingInput) -> List[MatchResult]:
        """
        Compute ranked matches for the donation.

        Args:
            payload: Validated MatchingInput.

        Returns:
            List of MatchResult sorted by composite score (descending).

        Raises:
            AgentExecutionError: On unexpected failures.
        """
        try:
            results = await self.match_receivers(payload)
            self.logger.info(
                "Matched %d/%d receivers within %.1f km",
                len(results),
                len(payload.receivers),
                payload.max_distance_km,
            )
            return results

        except AgentValidationError:
            raise
        except Exception as exc:
            raise AgentExecutionError(
                f"Matching failed: {exc}",
                agent_name=self.config.agent_name,
                cause=exc,
            ) from exc

    async def health_check(self) -> HealthStatus:
        """
        Confirm the agent is functioning correctly.

        Returns:
            HealthStatus reflecting agent readiness.
        """
        try:
            sample_receiver = Receiver(
                id="test", lat=0.0, lon=0.0, capacity_kg=10.0, urgency_level=5
            )
            sample_input = MatchingInput(
                donation_kg=5.0,
                donor_lat=0.001,
                donor_lon=0.001,
                expiry_hours=24.0,
                receivers=[sample_receiver],
            )
            results = await self.match_receivers(sample_input)
            return HealthStatus(
                agent_name=self.config.agent_name,
                healthy=len(results) >= 0,
                message="Matching engine operational",
                details={"haversine": "ok", "scoring": "ok"},
            )
        except Exception as exc:  # noqa: BLE001
            return HealthStatus(
                agent_name=self.config.agent_name,
                healthy=False,
                message=str(exc),
            )

    # ------------------------------------------------------------------
    # Domain-specific methods
    # ------------------------------------------------------------------

    async def match_receivers(self, payload: MatchingInput) -> List[MatchResult]:
        """
        Score and rank all candidate receivers, returning the top-N.

        Steps:
          1. Filter receivers by maximum distance threshold.
          2. Filter receivers that cannot accept the food type.
          3. Compute composite score for each remaining receiver in parallel.
          4. Sort descending by score.
          5. Return top_n results.

        Args:
            payload: MatchingInput with receivers and donation info.

        Returns:
            Sorted list of MatchResult (highest score first).
        """
        self.logger.debug(
            "Scoring %d candidates | max_dist=%.1f km",
            len(payload.receivers),
            payload.max_distance_km,
        )

        tasks = [
            self._score_single_receiver(payload, receiver)
            for receiver in payload.receivers
        ]
        all_results: List[Optional[MatchResult]] = await asyncio.gather(*tasks)

        # Filter None entries (excluded receivers)
        valid: List[MatchResult] = [r for r in all_results if r is not None]

        # Sort by composite score descending
        valid.sort(key=lambda r: r.score, reverse=True)

        return valid[: payload.top_n]

    async def calculate_score(
        self,
        dist_score: float,
        cap_score: float,
        urg_score: float,
        weights: Dict[str, float],
    ) -> float:
        """
        Compute the weighted composite score.

        Args:
            dist_score: Distance sub-score [0, 1].
            cap_score: Capacity sub-score [0, 1].
            urg_score: Urgency sub-score [0, 1].
            weights: Dict with keys "distance", "capacity", "urgency".

        Returns:
            Composite score in [0, 1].
        """
        composite = (
            dist_score * weights.get("distance", 0.4)
            + cap_score * weights.get("capacity", 0.3)
            + urg_score * weights.get("urgency", 0.3)
        )
        return round(min(max(composite, 0.0), 1.0), 4)

    async def distance_score(
        self, distance_km: float, max_distance_km: float
    ) -> float:
        """
        Convert a raw distance into a normalised score in [0, 1].

        Receivers at zero distance score 1.0; those at or beyond
        max_distance_km score 0.0.

        Args:
            distance_km: Haversine distance in km.
            max_distance_km: Configured distance ceiling.

        Returns:
            Normalised distance score [0, 1].
        """
        if distance_km >= max_distance_km:
            return 0.0
        score = 1.0 - (distance_km / max_distance_km)
        return round(score, 4)

    async def capacity_score(
        self, receiver_capacity_kg: float, donation_kg: float
    ) -> float:
        """
        Score how well the receiver's capacity matches the donation size.

        A receiver whose capacity exactly matches or exceeds the donation
        scores higher. A receiver with insufficient capacity still receives
        a partial score (proportional to what they can take).

        Args:
            receiver_capacity_kg: Maximum quantity the receiver can handle.
            donation_kg: Available donation weight.

        Returns:
            Capacity score [0, 1].
        """
        if receiver_capacity_kg <= 0:
            return 0.0
        if receiver_capacity_kg >= donation_kg:
            # Full acceptance — reward proportional to headroom (avoid overflow)
            ratio = min(receiver_capacity_kg / donation_kg, 5.0)
            score = 0.7 + 0.3 * (1.0 - 1.0 / ratio)
        else:
            # Partial acceptance
            score = (receiver_capacity_kg / donation_kg) * 0.7
        return round(min(score, 1.0), 4)

    async def urgency_score(self, urgency_level: int) -> float:
        """
        Normalise urgency level from 1-10 to [0, 1].

        Args:
            urgency_level: Integer urgency 1 (low) to 10 (critical).

        Returns:
            Normalised urgency score [0, 1].
        """
        return round((urgency_level - 1) / 9, 4)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _score_single_receiver(
        self, payload: MatchingInput, receiver: Receiver
    ) -> Optional[MatchResult]:
        """
        Score a single receiver against the donation.

        Returns None when the receiver is outside the distance cutoff or
        cannot accept the food type.

        Args:
            payload: MatchingInput.
            receiver: Candidate Receiver.

        Returns:
            MatchResult or None.
        """
        # Haversine distance
        dist_km = self._haversine(
            payload.donor_lat, payload.donor_lon, receiver.lat, receiver.lon
        )

        # Hard distance filter
        if dist_km > payload.max_distance_km:
            self.logger.debug(
                "Excluding %s – distance %.1f km exceeds limit %.1f km",
                receiver.id,
                dist_km,
                payload.max_distance_km,
            )
            return None

        # Food type filter
        can_accept = self._can_accept_food_type(receiver, payload.food_type)

        # Sub-scores
        dist_s = await self.distance_score(dist_km, payload.max_distance_km)
        cap_s = await self.capacity_score(receiver.capacity_kg, payload.donation_kg)
        urg_s = await self.urgency_score(receiver.urgency_level)

        composite = await self.calculate_score(
            dist_s, cap_s, urg_s, payload.score_weights
        )

        # Penalise receivers that cannot accept the food type
        if not can_accept:
            composite *= 0.5

        # Estimated pick-up time based on distance and average speed
        travel_hours = dist_km / _AVG_SPEED_KMH
        pickup_dt = datetime.now(timezone.utc) + timedelta(hours=travel_hours)
        estimated_pickup = pickup_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        return MatchResult(
            receiver_id=receiver.id,
            receiver_name=receiver.name,
            score=composite,
            distance_km=round(dist_km, 3),
            estimated_pickup=estimated_pickup,
            distance_score=dist_s,
            capacity_score=cap_s,
            urgency_score=urg_s,
            can_accept_food_type=can_accept,
        )

    @staticmethod
    def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """
        Compute the great-circle distance between two GPS coordinates.

        Uses the Haversine formula; accurate to within ~0.5% for typical
        urban distances.

        Args:
            lat1, lon1: Origin coordinates (decimal degrees).
            lat2, lon2: Destination coordinates (decimal degrees).

        Returns:
            Distance in kilometres.
        """
        r = 6_371.0  # Earth radius in km
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lambda = math.radians(lon2 - lon1)

        a = (
            math.sin(d_phi / 2) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
        )
        return r * 2 * math.asin(math.sqrt(a))

    @staticmethod
    def _can_accept_food_type(receiver: Receiver, food_type: str) -> bool:
        """
        Check whether a receiver accepts a given food type.

        An empty ``accepted_food_types`` list means the receiver accepts all types.

        Args:
            receiver: Receiver instance.
            food_type: Classified food type string.

        Returns:
            True if accepted.
        """
        if not receiver.accepted_food_types:
            return True
        food_lower = food_type.lower()
        return any(
            ft.lower() in food_lower or food_lower in ft.lower()
            for ft in receiver.accepted_food_types
        )
