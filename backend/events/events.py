"""
events/events.py
================
Typed domain event definitions for the RescueNet AI platform.

Every event in the system is a frozen dataclass carrying a unique
``event_id``, an ISO-8601 ``occurred_at`` timestamp, and domain-specific
payload fields.  Consumers receive strongly-typed objects — no raw dicts.

Events
------
DonationCreated      – A new food donation has been submitted.
FoodAnalyzed         – FoodAnalysisAgent has assessed the donation.
MatchCompleted       – MatchingAgent has ranked candidate receivers.
ReceiverNotified     – NotificationAgent delivered a message to the receiver.
DonorNotified        – NotificationAgent delivered a message to the donor.
WorkflowCompleted    – The full orchestration pipeline finished (success or failure).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Base event
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BaseEvent:
    """
    Common envelope shared by all domain events.

    Attributes:
        event_id:    Unique identifier for this event instance.
        donation_id: Identifier of the donation this event relates to.
        occurred_at: UTC timestamp when the event was produced.
    """

    event_id: str = field(default_factory=_new_id)
    donation_id: str = ""
    occurred_at: datetime = field(default_factory=_utcnow)

    @property
    def event_type(self) -> str:
        """Return the class name as the event-type string."""
        return self.__class__.__name__

    def to_dict(self) -> Dict[str, Any]:
        """Serialise to a plain dict (dates as ISO-8601 strings)."""
        return {
            "event_type": self.event_type,
            "event_id": self.event_id,
            "donation_id": self.donation_id,
            "occurred_at": self.occurred_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Concrete events
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DonationCreated(BaseEvent):
    """
    Published when a new food donation is submitted to the platform.

    Attributes:
        donor_id:     Internal donor identifier.
        description:  Free-text food description.
        quantity_kg:  Approximate weight in kg (optional).
        donor_lat:    Donor GPS latitude.
        donor_lon:    Donor GPS longitude.
    """

    donor_id: str = ""
    description: str = ""
    quantity_kg: Optional[float] = None
    donor_lat: float = 0.0
    donor_lon: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "donor_id": self.donor_id,
            "description": self.description,
            "quantity_kg": self.quantity_kg,
            "donor_lat": self.donor_lat,
            "donor_lon": self.donor_lon,
        }


@dataclass(frozen=True)
class FoodAnalyzed(BaseEvent):
    """
    Published after FoodAnalysisAgent completes its assessment.

    Attributes:
        food_type:    Classified food category.
        expiry_hours: Estimated remaining shelf-life in hours.
        freshness:    Freshness score 0-100.
        confidence:   Confidence score 0-100.
        safe:         True when food is safe for redistribution.
    """

    food_type: str = ""
    expiry_hours: float = 0.0
    freshness: float = 0.0
    confidence: float = 0.0
    safe: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "food_type": self.food_type,
            "expiry_hours": self.expiry_hours,
            "freshness": self.freshness,
            "confidence": self.confidence,
            "safe": self.safe,
        }


@dataclass(frozen=True)
class MatchCompleted(BaseEvent):
    """
    Published after MatchingAgent ranks candidate receivers.

    Attributes:
        total_candidates: Total receivers evaluated.
        matched_count:    Receivers that passed the distance/type filter.
        best_receiver_id: ID of the top-ranked receiver (empty if none matched).
        best_score:       Composite score of the top receiver.
    """

    total_candidates: int = 0
    matched_count: int = 0
    best_receiver_id: str = ""
    best_score: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "total_candidates": self.total_candidates,
            "matched_count": self.matched_count,
            "best_receiver_id": self.best_receiver_id,
            "best_score": self.best_score,
        }


@dataclass(frozen=True)
class ReceiverNotified(BaseEvent):
    """
    Published after the best receiver is notified.

    Attributes:
        receiver_id:      Internal receiver identifier.
        channel:          Delivery channel used.
        notification_id:  Provider notification ID.
        status:           Delivery status string.
    """

    receiver_id: str = ""
    channel: str = ""
    notification_id: str = ""
    status: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "receiver_id": self.receiver_id,
            "channel": self.channel,
            "notification_id": self.notification_id,
            "status": self.status,
        }


@dataclass(frozen=True)
class DonorNotified(BaseEvent):
    """
    Published after the donor is sent a confirmation notification.

    Attributes:
        donor_id:        Internal donor identifier.
        channel:         Delivery channel used.
        notification_id: Provider notification ID.
        status:          Delivery status string.
    """

    donor_id: str = ""
    channel: str = ""
    notification_id: str = ""
    status: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "donor_id": self.donor_id,
            "channel": self.channel,
            "notification_id": self.notification_id,
            "status": self.status,
        }


@dataclass(frozen=True)
class WorkflowCompleted(BaseEvent):
    """
    Published when the full orchestration pipeline finishes.

    Attributes:
        final_status:    WorkflowStatus string (COMPLETED or FAILED).
        duration_ms:     Total wall-clock time for the workflow in milliseconds.
        error:           Error message when final_status is FAILED.
        steps_executed:  Number of pipeline steps that ran.
    """

    final_status: str = ""
    duration_ms: float = 0.0
    error: Optional[str] = None
    steps_executed: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            **super().to_dict(),
            "final_status": self.final_status,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "steps_executed": self.steps_executed,
        }
