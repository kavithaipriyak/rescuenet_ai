"""
schemas/notification.py
=======================
Pydantic v2 request and response models for the notification endpoint.

These API-layer models decouple the public contract from the internal
NotificationInput / DeliveryReceipt agent models.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------


class NotifyRequest(BaseModel):
    """
    POST /agents/notify request body.

    Triggers a notification to either a donor or a receiver via a
    specific delivery channel.
    """

    channel: Literal["email", "sms", "push"] = Field(
        ...,
        description="Delivery channel to use",
        examples=["email"],
    )
    recipient_type: Literal["receiver", "donor"] = Field(
        ...,
        description="Whether the target is a food receiver or a food donor",
        examples=["receiver"],
    )
    recipient_id: str = Field(
        ...,
        description="Internal platform user / organisation ID",
        examples=["shelter-42"],
    )
    recipient_contact: str = Field(
        ...,
        description=(
            "Delivery contact detail for the chosen channel: "
            "email address, E.164 phone number, or FCM device token"
        ),
        examples=["shelter@example.com"],
    )
    subject: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Notification subject / title",
        examples=["Food Donation Available – 5 kg Apples"],
    )
    body: str = Field(
        ...,
        min_length=1,
        max_length=4_000,
        description="Main notification body text",
        examples=["5 kg of fresh apples are ready for pick-up at 12 Main St."],
    )
    priority: Literal["low", "normal", "high"] = Field(
        default="normal",
        description="Message delivery priority",
        examples=["normal"],
    )
    metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional provider-specific metadata (e.g. FCM notification object)",
    )

    @field_validator("recipient_contact")
    @classmethod
    def contact_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("recipient_contact must not be blank")
        return v.strip()

    model_config = {
        "json_schema_extra": {
            "example": {
                "channel": "email",
                "recipient_type": "receiver",
                "recipient_id": "shelter-42",
                "recipient_contact": "shelter@example.com",
                "subject": "Food Donation Available – 5 kg Apples",
                "body": "5 kg of fresh apples are ready for pick-up at 12 Main St.",
                "priority": "normal",
            }
        }
    }


# ---------------------------------------------------------------------------
# Response
# ---------------------------------------------------------------------------


class NotifyResponse(BaseModel):
    """
    POST /agents/notify success response body.

    Returns the delivery receipt from the channel adapter.
    """

    notification_id: str = Field(
        ..., description="Unique identifier for this notification attempt"
    )
    channel: str = Field(..., description="Channel used for delivery")
    recipient_id: str = Field(..., description="Internal recipient identifier")
    recipient_contact: str = Field(..., description="Contact detail used for delivery")
    status: Literal["sent", "failed", "queued", "retrying"] = Field(
        ..., description="Delivery status"
    )
    provider_message_id: Optional[str] = Field(
        default=None, description="Provider-assigned message ID (when available)"
    )
    error: Optional[str] = Field(
        default=None, description="Error detail when status is 'failed'"
    )
    sent_at: Optional[datetime] = Field(
        default=None, description="UTC timestamp when the message was accepted by the provider"
    )
    attempt_count: int = Field(
        default=1, ge=1, description="Number of delivery attempts made"
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "notification_id": "9ea56a13-0438-4c11-a534-afb7b00c4cc3",
                "channel": "email",
                "recipient_id": "shelter-42",
                "recipient_contact": "shelter@example.com",
                "status": "sent",
                "provider_message_id": "stub-email-abc123",
                "sent_at": "2026-07-28T04:09:23Z",
                "attempt_count": 1,
            }
        }
    }


# ---------------------------------------------------------------------------
# Health check response (shared across all routes)
# ---------------------------------------------------------------------------


class AgentHealthItem(BaseModel):
    """Health status for a single agent."""

    agent_name: str
    healthy: bool
    message: str = ""
    details: Dict[str, Any] = Field(default_factory=dict)
    checked_at: Optional[datetime] = None

    model_config = {"json_schema_extra": {}}


class HealthResponse(BaseModel):
    """
    GET /agents/health response body.

    Aggregates health status from all three agents.
    """

    status: Literal["ok", "degraded", "unhealthy"] = Field(
        ..., description="Overall system health"
    )
    agents: Dict[str, AgentHealthItem] = Field(
        ..., description="Per-agent health details keyed by agent name"
    )
    version: str = Field(..., description="Application version")
    environment: str = Field(..., description="Deployment environment")

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "ok",
                "agents": {
                    "food-analysis": {"agent_name": "food-analysis", "healthy": True, "message": "Rule engine operational"},
                    "matching": {"agent_name": "matching", "healthy": True, "message": "Matching engine operational"},
                    "notification": {"agent_name": "notification", "healthy": True, "message": "All channels operational"},
                },
                "version": "1.0.0",
                "environment": "development",
            }
        }
    }
