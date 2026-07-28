"""
food_analysis_agent.py
======================
RescueNet AI agent responsible for analysing food donations.

Given a textual description (and optional image metadata) of a donated item,
the agent determines:

  - Food category / type
  - Estimated remaining shelf-life in hours
  - Freshness score (0-100)
  - Confidence score (0-100)
  - Safety verdict

The current implementation uses a deterministic rule-engine that can be
swapped for an ML model or external API without changing the public interface.

Usage example::

    from backend.agents.food_analysis_agent import FoodAnalysisAgent, FoodAnalysisInput
    from backend.agents.base_agent import AgentConfig

    agent = FoodAnalysisAgent(AgentConfig(agent_name="food-analysis"))
    result = await agent.run(FoodAnalysisInput(description="Fresh apples, purchased today"))
    print(result.data)   # FoodAnalysisOutput dict
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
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
# Input / Output models
# ---------------------------------------------------------------------------


class FoodAnalysisInput(BaseModel):
    """Input payload for the FoodAnalysisAgent."""

    description: str = Field(
        ...,
        min_length=3,
        max_length=1_000,
        description="Human-readable description of the food item",
    )
    storage_condition: str = Field(
        default="ambient",
        description="Storage method: 'ambient' | 'refrigerated' | 'frozen'",
    )
    donor_reported_expiry: Optional[datetime] = Field(
        default=None,
        description="Optional donor-reported best-before or expiry date (UTC)",
    )
    quantity_kg: Optional[float] = Field(
        default=None, ge=0.0, description="Approximate weight in kilograms"
    )
    image_metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional dict of extracted image features (colour histogram, etc.)",
    )

    @field_validator("storage_condition")
    @classmethod
    def validate_storage(cls, v: str) -> str:
        allowed = {"ambient", "refrigerated", "frozen"}
        v = v.lower().strip()
        if v not in allowed:
            raise ValueError(f"storage_condition must be one of {allowed}")
        return v


class FoodAnalysisOutput(BaseModel):
    """Structured output returned by FoodAnalysisAgent."""

    food_type: str = Field(..., description="Classified food category")
    expiry_hours: float = Field(..., ge=0, description="Estimated remaining shelf-life in hours")
    freshness: float = Field(..., ge=0, le=100, description="Freshness score 0-100")
    confidence: float = Field(..., ge=0, le=100, description="Confidence in the assessment 0-100")
    safe: bool = Field(..., description="True when food is deemed safe for redistribution")
    analysis_notes: str = Field(default="", description="Human-readable rationale")
    analysed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp of this analysis",
    )

    def to_api_dict(self) -> Dict[str, Any]:
        """Serialise to the canonical API response shape."""
        return {
            "food_type": self.food_type,
            "expiry_hours": round(self.expiry_hours, 1),
            "freshness": round(self.freshness, 1),
            "confidence": round(self.confidence, 1),
            "safe": self.safe,
        }


# ---------------------------------------------------------------------------
# Rule-engine knowledge base
# ---------------------------------------------------------------------------

# Each entry: (regex pattern, food_type, base_expiry_hours_ambient, base_freshness)
_FOOD_RULES: List[tuple] = [
    # Fruits & vegetables
    (r"\b(apple|apples)\b",          "Fruit - Apple",          72,  90),
    (r"\b(banana|bananas)\b",        "Fruit - Banana",         48,  85),
    (r"\b(tomato|tomatoes)\b",       "Vegetable - Tomato",     96,  85),
    (r"\b(lettuce|salad leaves)\b",  "Vegetable - Leafy",      24,  80),
    (r"\b(carrot|carrots)\b",        "Vegetable - Root",       168, 90),
    (r"\b(potato|potatoes)\b",       "Vegetable - Root",       336, 88),
    (r"\b(onion|onions)\b",          "Vegetable - Allium",     720, 92),
    (r"\b(spinach|kale|greens)\b",   "Vegetable - Leafy",      18,  75),
    (r"\b(strawberr)",               "Fruit - Berry",          24,  80),
    (r"\b(grape|grapes)\b",          "Fruit - Grape",          96,  82),
    (r"\b(mango|mangoes)\b",         "Fruit - Mango",          72,  85),
    # Bakery
    (r"\b(bread|loaf|baguette)\b",   "Bakery",                 48,  78),
    (r"\b(cake|cakes)\b",            "Bakery - Cake",          36,  75),
    (r"\b(biscuit|cookie|cracker)",  "Bakery - Dry",           720, 88),
    # Dairy
    (r"\b(milk)\b",                  "Dairy - Milk",           48,  85),
    (r"\b(cheese)\b",                "Dairy - Cheese",         336, 80),
    (r"\b(yogurt|yoghurt)\b",        "Dairy - Yogurt",         72,  82),
    (r"\b(butter)\b",                "Dairy - Butter",         336, 87),
    # Meat / protein
    (r"\b(chicken|poultry)\b",       "Meat - Poultry",         24,  80),
    (r"\b(beef|lamb|pork|meat)\b",   "Meat - Red",             24,  78),
    (r"\b(fish|salmon|tuna)\b",      "Seafood",                18,  75),
    (r"\b(egg|eggs)\b",              "Eggs",                   480, 88),
    # Prepared / canned
    (r"\b(rice)\b",                  "Grain - Rice",           8760, 92),
    (r"\b(pasta|noodle)\b",          "Grain - Pasta",          8760, 92),
    (r"\b(can|canned|tin)\b",        "Canned Goods",           26280, 95),
    (r"\b(soup)\b",                  "Prepared - Soup",        48,  70),
    (r"\b(sandwich)\b",              "Prepared - Sandwich",    6,   65),
    (r"\b(cooked|meal|leftover)\b",  "Prepared - Meal",        6,   60),
]

# Storage multipliers on the base ambient expiry
_STORAGE_MULTIPLIER = {
    "ambient":      1.0,
    "refrigerated": 2.5,
    "frozen":       10.0,
}

# Keywords that immediately flag the food as suspicious / unsafe
_UNSAFE_KEYWORDS = re.compile(
    r"\b(mould|mold|rotten|rot|spoil|smelly|stale|expired|past.?date|unsafe|bad)\b",
    re.IGNORECASE,
)

# Keywords that suggest the food is very fresh
_FRESH_KEYWORDS = re.compile(
    r"\b(fresh|just.?picked|just.?made|today|this.?morning|new|unopened)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class FoodAnalysisAgent(BaseAgent[FoodAnalysisInput, FoodAnalysisOutput]):
    """
    Analyse food donations and return a structured safety assessment.

    The agent can operate stand-alone (rule-based) or be extended to
    call an external ML inference endpoint by overriding execute().

    Args:
        config: AgentConfig with name, timeouts, etc.
        min_safe_freshness: Freshness threshold below which safe=False.
        min_safe_expiry_hours: Expiry threshold below which safe=False.
    """

    def __init__(
        self,
        config: AgentConfig,
        min_safe_freshness: float = 40.0,
        min_safe_expiry_hours: float = 6.0,
    ) -> None:
        super().__init__(config)
        self.min_safe_freshness = min_safe_freshness
        self.min_safe_expiry_hours = min_safe_expiry_hours

    # ------------------------------------------------------------------
    # BaseAgent abstract methods
    # ------------------------------------------------------------------

    async def validate(self, payload: FoodAnalysisInput) -> bool:
        """
        Validate the incoming food analysis request.

        Args:
            payload: FoodAnalysisInput to validate.

        Returns:
            True if payload is valid.

        Raises:
            AgentValidationError: On invalid input.
        """
        if not payload.description or not payload.description.strip():
            raise AgentValidationError(
                "description must not be empty",
                agent_name=self.config.agent_name,
            )
        if len(payload.description.strip()) < 3:
            raise AgentValidationError(
                "description is too short to classify",
                agent_name=self.config.agent_name,
            )
        return True

    async def execute(self, payload: FoodAnalysisInput) -> FoodAnalysisOutput:
        """
        Run the full food analysis pipeline.

        Args:
            payload: Validated FoodAnalysisInput.

        Returns:
            FoodAnalysisOutput with all assessment fields populated.

        Raises:
            AgentExecutionError: On unexpected analysis failures.
        """
        try:
            self.logger.debug("Classifying food | description=%r", payload.description[:80])

            food_type = await self.classify_food(payload.description)
            expiry_hours = await self.estimate_expiry(payload)
            freshness = await self.freshness_score(payload, expiry_hours)
            confidence = await self.confidence_score(payload, food_type)
            is_safe, notes = await self._compute_safety(payload, freshness, expiry_hours)

            return FoodAnalysisOutput(
                food_type=food_type,
                expiry_hours=expiry_hours,
                freshness=freshness,
                confidence=confidence,
                safe=is_safe,
                analysis_notes=notes,
            )

        except AgentValidationError:
            raise
        except Exception as exc:
            raise AgentExecutionError(
                f"Food analysis failed: {exc}",
                agent_name=self.config.agent_name,
                cause=exc,
            ) from exc

    async def health_check(self) -> HealthStatus:
        """
        Verify the agent is operational.

        Returns:
            HealthStatus – healthy when the rule engine loads correctly.
        """
        try:
            # Simple smoke-test: classify a known item
            result = await self.classify_food("fresh apple")
            healthy = result != "Unknown"
            return HealthStatus(
                agent_name=self.config.agent_name,
                healthy=healthy,
                message="Rule engine operational" if healthy else "Classification returned Unknown",
                details={"rule_count": len(_FOOD_RULES)},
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

    async def validate_food(self, description: str) -> bool:
        """
        Quick check whether a description represents a recognisable food item.

        Args:
            description: Free-text food description.

        Returns:
            True if at least one rule matches the description.
        """
        description_lower = description.lower()
        for pattern, *_ in _FOOD_RULES:
            if re.search(pattern, description_lower, re.IGNORECASE):
                return True
        return False

    async def classify_food(self, description: str) -> str:
        """
        Identify the food category from the description.

        Iterates through the rule-engine knowledge base and returns the
        category of the first matching rule. Returns "Unknown" when no
        rule matches.

        Args:
            description: Free-text food description.

        Returns:
            Food type string, e.g. "Fruit - Apple" or "Unknown".
        """
        description_lower = description.lower()
        for pattern, food_type, *_ in _FOOD_RULES:
            if re.search(pattern, description_lower, re.IGNORECASE):
                self.logger.debug("Classified as %r via pattern %r", food_type, pattern)
                return food_type
        self.logger.debug("No classification rule matched; returning Unknown")
        return "Unknown"

    async def estimate_expiry(self, payload: FoodAnalysisInput) -> float:
        """
        Estimate remaining shelf-life in hours.

        Priority order:
          1. Donor-reported expiry date (most accurate)
          2. Rule-engine base value adjusted for storage condition

        Args:
            payload: FoodAnalysisInput including description and storage_condition.

        Returns:
            Estimated shelf-life in hours (>= 0).
        """
        now = datetime.now(timezone.utc)

        # Use donor-reported expiry if available
        if payload.donor_reported_expiry:
            delta = payload.donor_reported_expiry - now
            hours = max(0.0, delta.total_seconds() / 3600)
            self.logger.debug("Using donor-reported expiry: %.1f hours", hours)
            return round(hours, 1)

        # Fall back to rule-engine
        description_lower = payload.description.lower()
        multiplier = _STORAGE_MULTIPLIER.get(payload.storage_condition, 1.0)

        for pattern, _, base_hours, _ in _FOOD_RULES:
            if re.search(pattern, description_lower, re.IGNORECASE):
                adjusted = base_hours * multiplier

                # Fresh keywords boost expiry by 20%
                if _FRESH_KEYWORDS.search(payload.description):
                    adjusted *= 1.2

                # Unsafe keywords nullify remaining life
                if _UNSAFE_KEYWORDS.search(payload.description):
                    adjusted = 0.0

                self.logger.debug(
                    "Expiry estimate: %.1f hours (base=%d × %.1f)",
                    adjusted, base_hours, multiplier
                )
                return round(adjusted, 1)

        # Generic default for unclassified items
        return round(24.0 * multiplier, 1)

    async def freshness_score(
        self, payload: FoodAnalysisInput, expiry_hours: float
    ) -> float:
        """
        Calculate a freshness score between 0 and 100.

        The score combines:
          - Remaining shelf-life proportion (60% weight)
          - Keyword sentiment (30% weight)
          - Image metadata hints when available (10% weight)

        Args:
            payload: FoodAnalysisInput.
            expiry_hours: Already-estimated expiry in hours.

        Returns:
            Freshness score in [0, 100].
        """
        # Locate rule baseline
        description_lower = payload.description.lower()
        base_freshness: float = 75.0  # default when no rule matched

        multiplier = _STORAGE_MULTIPLIER.get(payload.storage_condition, 1.0)

        for pattern, _, base_hours, base_fresh in _FOOD_RULES:
            if re.search(pattern, description_lower, re.IGNORECASE):
                max_hours = base_hours * multiplier
                if max_hours > 0:
                    proportion = min(expiry_hours / max_hours, 1.0)
                    base_freshness = base_fresh * proportion
                break

        # Keyword adjustments
        keyword_delta = 0.0
        if _FRESH_KEYWORDS.search(payload.description):
            keyword_delta = 10.0
        if _UNSAFE_KEYWORDS.search(payload.description):
            keyword_delta = -40.0

        # Image metadata hint (placeholder for ML integration)
        image_delta = 0.0
        if payload.image_metadata:
            image_delta = float(payload.image_metadata.get("freshness_hint", 0.0))

        score = base_freshness * 0.6 + keyword_delta * 0.3 + image_delta * 0.1
        score = max(0.0, min(100.0, score))
        return round(score, 2)

    async def confidence_score(
        self, payload: FoodAnalysisInput, food_type: str
    ) -> float:
        """
        Estimate how confident the agent is in its assessment (0-100).

        Confidence rises with:
          - A successful rule-engine match (not "Unknown")
          - A donor-provided expiry date
          - The presence of image metadata

        Args:
            payload: FoodAnalysisInput.
            food_type: The classified food type string.

        Returns:
            Confidence score in [0, 100].
        """
        score = 50.0

        if food_type != "Unknown":
            score += 25.0

        if payload.donor_reported_expiry:
            score += 15.0

        if payload.image_metadata:
            score += 10.0

        # Longer, more detailed descriptions increase confidence
        word_count = len(payload.description.split())
        score += min(word_count * 0.5, 10.0)

        return round(min(score, 100.0), 2)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _compute_safety(
        self,
        payload: FoodAnalysisInput,
        freshness: float,
        expiry_hours: float,
    ) -> tuple[bool, str]:
        """
        Determine whether the food is safe for redistribution.

        Args:
            payload: FoodAnalysisInput.
            freshness: Calculated freshness score.
            expiry_hours: Estimated remaining shelf-life.

        Returns:
            Tuple of (is_safe, human-readable notes string).
        """
        notes: List[str] = []

        # Hard fail: unsafe keyword in description
        if _UNSAFE_KEYWORDS.search(payload.description):
            return False, "Description contains indicators of spoilage or unsafe condition."

        if expiry_hours <= 0:
            return False, "Food has zero remaining shelf-life."

        if expiry_hours < self.min_safe_expiry_hours:
            notes.append(f"Low remaining shelf-life ({expiry_hours:.1f}h < {self.min_safe_expiry_hours}h minimum).")

        if freshness < self.min_safe_freshness:
            notes.append(f"Freshness below threshold ({freshness:.1f} < {self.min_safe_freshness}).")

        if notes:
            return False, " ".join(notes)

        return True, "Food meets redistribution standards."
