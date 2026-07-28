"""
notification_agent.py
=====================
RescueNet AI agent responsible for delivering notifications to donors
and receivers across multiple channels (Email / SMS / Push).

Architecture
------------
The agent uses the **Strategy** pattern.  Three abstract channel adapters
(EmailAdapter, SmsAdapter, PushAdapter) define the interface; concrete
implementations are injected at construction time.  This makes the agent
trivially testable with mock adapters and allows channels to be swapped
without touching agent logic.

Retry / failure handling
------------------------
Each notification attempt is wrapped with the base-class retry logic.
Additionally, ``retry_failed()`` can be called explicitly to flush any
notifications that landed in the internal dead-letter queue.

Usage example::

    from backend.agents.notification_agent import (
        NotificationAgent,
        NotificationInput,
        StubEmailAdapter,
        StubSmsAdapter,
        StubPushAdapter,
    )
    from backend.agents.base_agent import AgentConfig

    agent = NotificationAgent(
        config=AgentConfig(agent_name="notification"),
        email_adapter=StubEmailAdapter(),
        sms_adapter=StubSmsAdapter(),
        push_adapter=StubPushAdapter(),
    )
    result = await agent.run(
        NotificationInput(
            channel="email",
            recipient_type="receiver",
            recipient_id="r-123",
            recipient_contact="shelter@example.com",
            subject="Food Donation Available",
            body="5 kg of fresh apples are ready for pick-up.",
        )
    )
    print(result.data)
"""

from __future__ import annotations

import abc
import asyncio
import uuid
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
# Channel adapter interface
# ---------------------------------------------------------------------------


class ChannelAdapter(abc.ABC):
    """
    Abstract base class for notification channel implementations.

    Concrete adapters (e.g. SendGrid, Twilio, Firebase) must implement
    ``send()``.  They are injected into the agent rather than hard-coded,
    enabling easy swapping and mocking.
    """

    @abc.abstractmethod
    async def send(
        self,
        recipient_contact: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "DeliveryReceipt":
        """
        Deliver a single notification.

        Args:
            recipient_contact: Email address, phone number, or device token.
            subject: Notification subject / title.
            body: Main notification body.
            metadata: Optional extra data passed to the provider.

        Returns:
            DeliveryReceipt with delivery status.
        """

    @abc.abstractmethod
    async def health_check(self) -> bool:
        """Return True when the underlying provider is reachable."""

    @property
    @abc.abstractmethod
    def channel_name(self) -> str:
        """Short human-readable name of this channel, e.g. 'email'."""


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class DeliveryReceipt(BaseModel):
    """Proof of a single notification delivery attempt."""

    notification_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique ID for this notification attempt",
    )
    channel: str = Field(..., description="Channel used: email | sms | push")
    recipient_id: str = Field(..., description="Internal recipient identifier")
    recipient_contact: str = Field(..., description="Email/phone/token used for delivery")
    status: str = Field(
        ..., description="Delivery status: sent | failed | queued | retrying"
    )
    provider_message_id: Optional[str] = Field(
        default=None, description="Provider-assigned message ID"
    )
    error: Optional[str] = Field(default=None, description="Error detail when status=failed")
    sent_at: Optional[datetime] = Field(default=None, description="UTC timestamp of delivery")
    attempt_count: int = Field(default=1, ge=1)

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}


class NotificationInput(BaseModel):
    """Input payload for the NotificationAgent."""

    channel: str = Field(
        ..., description="Delivery channel: 'email' | 'sms' | 'push'"
    )
    recipient_type: str = Field(
        ..., description="Recipient role: 'receiver' | 'donor'"
    )
    recipient_id: str = Field(..., description="Internal user / organisation ID")
    recipient_contact: str = Field(
        ..., description="Contact details for the chosen channel (email/phone/token)"
    )
    subject: str = Field(
        ..., min_length=1, max_length=200, description="Notification subject / title"
    )
    body: str = Field(
        ..., min_length=1, max_length=4_000, description="Main notification body"
    )
    metadata: Optional[Dict[str, Any]] = Field(
        default=None, description="Optional provider-specific extras"
    )
    priority: str = Field(
        default="normal", description="Message priority: 'low' | 'normal' | 'high'"
    )

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, v: str) -> str:
        allowed = {"email", "sms", "push"}
        v = v.lower().strip()
        if v not in allowed:
            raise ValueError(f"channel must be one of {allowed}")
        return v

    @field_validator("recipient_type")
    @classmethod
    def validate_recipient_type(cls, v: str) -> str:
        allowed = {"receiver", "donor"}
        v = v.lower().strip()
        if v not in allowed:
            raise ValueError(f"recipient_type must be one of {allowed}")
        return v

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, v: str) -> str:
        allowed = {"low", "normal", "high"}
        v = v.lower().strip()
        if v not in allowed:
            raise ValueError(f"priority must be one of {allowed}")
        return v


class NotificationLog(BaseModel):
    """Persistent log record for a notification attempt."""

    log_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    notification_id: str
    channel: str
    recipient_id: str
    recipient_type: str
    subject: str
    status: str
    error: Optional[str] = None
    logged_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = {"json_encoders": {datetime: lambda v: v.isoformat()}}


# ---------------------------------------------------------------------------
# Stub adapters (for development / testing)
# ---------------------------------------------------------------------------


class StubEmailAdapter(ChannelAdapter):
    """In-memory email adapter for development and unit tests."""

    channel_name = "email"
    sent: List[Dict[str, Any]] = []

    async def send(
        self,
        recipient_contact: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryReceipt:
        self.sent.append(
            {"to": recipient_contact, "subject": subject, "body": body}
        )
        return DeliveryReceipt(
            channel="email",
            recipient_id=recipient_contact,
            recipient_contact=recipient_contact,
            status="sent",
            provider_message_id=f"stub-email-{uuid.uuid4().hex[:8]}",
            sent_at=datetime.now(timezone.utc),
        )

    async def health_check(self) -> bool:
        return True


class StubSmsAdapter(ChannelAdapter):
    """In-memory SMS adapter for development and unit tests."""

    channel_name = "sms"
    sent: List[Dict[str, Any]] = []

    async def send(
        self,
        recipient_contact: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryReceipt:
        self.sent.append({"to": recipient_contact, "body": body})
        return DeliveryReceipt(
            channel="sms",
            recipient_id=recipient_contact,
            recipient_contact=recipient_contact,
            status="sent",
            provider_message_id=f"stub-sms-{uuid.uuid4().hex[:8]}",
            sent_at=datetime.now(timezone.utc),
        )

    async def health_check(self) -> bool:
        return True


class StubPushAdapter(ChannelAdapter):
    """In-memory push notification adapter for development and unit tests."""

    channel_name = "push"
    sent: List[Dict[str, Any]] = []

    async def send(
        self,
        recipient_contact: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryReceipt:
        self.sent.append({"token": recipient_contact, "title": subject, "body": body})
        return DeliveryReceipt(
            channel="push",
            recipient_id=recipient_contact,
            recipient_contact=recipient_contact,
            status="sent",
            provider_message_id=f"stub-push-{uuid.uuid4().hex[:8]}",
            sent_at=datetime.now(timezone.utc),
        )

    async def health_check(self) -> bool:
        return True


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class NotificationAgent(BaseAgent[NotificationInput, DeliveryReceipt]):
    """
    Send notifications to donors and receivers via configurable channels.

    Channels are injected as adapter objects, making it straightforward to
    swap stub adapters in tests for real provider adapters in production
    (SendGrid, Twilio, Firebase FCM, etc.).

    Args:
        config: AgentConfig with name, timeouts, etc.
        email_adapter: Implementation of ChannelAdapter for email.
        sms_adapter: Implementation of ChannelAdapter for SMS.
        push_adapter: Implementation of ChannelAdapter for push notifications.
        max_dlq_size: Maximum number of failed notifications kept in the
                      dead-letter queue before oldest entries are evicted.
    """

    def __init__(
        self,
        config: AgentConfig,
        email_adapter: Optional[ChannelAdapter] = None,
        sms_adapter: Optional[ChannelAdapter] = None,
        push_adapter: Optional[ChannelAdapter] = None,
        max_dlq_size: int = 500,
    ) -> None:
        super().__init__(config)
        self._adapters: Dict[str, ChannelAdapter] = {}
        if email_adapter:
            self._adapters["email"] = email_adapter
        if sms_adapter:
            self._adapters["sms"] = sms_adapter
        if push_adapter:
            self._adapters["push"] = push_adapter

        # Dead-letter queue for failed notifications
        self._dlq: List[NotificationInput] = []
        self._max_dlq_size = max_dlq_size

        # In-memory notification log (swap for DB persistence in production)
        self._log: List[NotificationLog] = []

    # ------------------------------------------------------------------
    # BaseAgent abstract methods
    # ------------------------------------------------------------------

    async def validate(self, payload: NotificationInput) -> bool:
        """
        Validate that the requested channel is configured.

        Args:
            payload: NotificationInput to validate.

        Returns:
            True when the channel adapter is available.

        Raises:
            AgentValidationError: When the channel is not configured.
        """
        if payload.channel not in self._adapters:
            raise AgentValidationError(
                f"Channel '{payload.channel}' is not configured. "
                f"Available channels: {list(self._adapters.keys())}",
                agent_name=self.config.agent_name,
            )
        if not payload.recipient_contact.strip():
            raise AgentValidationError(
                "recipient_contact must not be empty",
                agent_name=self.config.agent_name,
            )
        return True

    async def execute(self, payload: NotificationInput) -> DeliveryReceipt:
        """
        Deliver the notification via the appropriate channel adapter.

        Routes to notify_receiver() or notify_donor() depending on
        recipient_type, then logs the result.

        Args:
            payload: Validated NotificationInput.

        Returns:
            DeliveryReceipt with delivery status.

        Raises:
            AgentExecutionError: On unexpected adapter failures.
        """
        try:
            if payload.recipient_type == "receiver":
                receipt = await self.notify_receiver(payload)
            else:
                receipt = await self.notify_donor(payload)

            await self.log_notification(payload, receipt)
            return receipt

        except AgentValidationError:
            raise
        except Exception as exc:
            raise AgentExecutionError(
                f"Notification failed: {exc}",
                agent_name=self.config.agent_name,
                cause=exc,
            ) from exc

    async def health_check(self) -> HealthStatus:
        """
        Verify all configured channel adapters are reachable.

        Returns:
            HealthStatus with per-channel health details.
        """
        details: Dict[str, Any] = {}
        all_healthy = True

        tasks = {
            name: adapter.health_check()
            for name, adapter in self._adapters.items()
        }
        results = await asyncio.gather(*tasks.values(), return_exceptions=True)

        for (name, _), result in zip(tasks.items(), results):
            if isinstance(result, Exception):
                details[name] = "error"
                all_healthy = False
            else:
                details[name] = "ok" if result else "degraded"
                if not result:
                    all_healthy = False

        details["dlq_size"] = len(self._dlq)
        details["log_size"] = len(self._log)

        return HealthStatus(
            agent_name=self.config.agent_name,
            healthy=all_healthy,
            message="All channels operational" if all_healthy else "One or more channels degraded",
            details=details,
        )

    # ------------------------------------------------------------------
    # Domain-specific methods
    # ------------------------------------------------------------------

    async def notify_receiver(self, payload: NotificationInput) -> DeliveryReceipt:
        """
        Deliver a notification to a food receiver / NGO.

        Prepends a receiver-specific prefix to the subject line for
        easier inbox filtering, then delegates to the channel adapter.

        Args:
            payload: NotificationInput for the receiver.

        Returns:
            DeliveryReceipt from the channel adapter.
        """
        self.logger.info(
            "Notifying receiver | id=%s channel=%s",
            payload.recipient_id,
            payload.channel,
        )

        subject = f"[RescueNet – Food Available] {payload.subject}"
        body = (
            f"Dear Receiver,\n\n"
            f"{payload.body}\n\n"
            f"Please log in to the RescueNet platform to confirm pick-up.\n"
            f"Thank you for helping redistribute food!"
        )

        return await self._dispatch(payload, subject, body)

    async def notify_donor(self, payload: NotificationInput) -> DeliveryReceipt:
        """
        Deliver a notification to a food donor.

        Prepends a donor-specific prefix to the subject line, then
        delegates to the channel adapter.

        Args:
            payload: NotificationInput for the donor.

        Returns:
            DeliveryReceipt from the channel adapter.
        """
        self.logger.info(
            "Notifying donor | id=%s channel=%s",
            payload.recipient_id,
            payload.channel,
        )

        subject = f"[RescueNet – Donation Update] {payload.subject}"
        body = (
            f"Dear Donor,\n\n"
            f"{payload.body}\n\n"
            f"Thank you for your generous food donation!\n"
            f"– The RescueNet Team"
        )

        return await self._dispatch(payload, subject, body)

    async def retry_failed(self, max_retries: int = 3) -> List[DeliveryReceipt]:
        """
        Attempt to re-deliver all notifications in the dead-letter queue.

        Successfully delivered notifications are removed from the DLQ.
        Notifications that continue to fail remain in the DLQ.

        Args:
            max_retries: Number of attempts per DLQ entry.

        Returns:
            List of DeliveryReceipt for every re-delivery attempt.
        """
        if not self._dlq:
            self.logger.info("DLQ is empty — nothing to retry")
            return []

        self.logger.info("Retrying %d failed notifications", len(self._dlq))
        receipts: List[DeliveryReceipt] = []
        still_failed: List[NotificationInput] = []

        for queued_payload in self._dlq:
            success = False
            for attempt in range(1, max_retries + 1):
                try:
                    receipt = await self.run(queued_payload)
                    if receipt.success:
                        receipts.append(receipt.data)  # type: ignore[arg-type]
                        success = True
                        break
                except Exception as exc:  # noqa: BLE001
                    self.logger.warning(
                        "DLQ retry attempt %d/%d failed | id=%s error=%s",
                        attempt,
                        max_retries,
                        queued_payload.recipient_id,
                        exc,
                    )
                    await asyncio.sleep(2 ** attempt)

            if not success:
                still_failed.append(queued_payload)
                receipts.append(
                    DeliveryReceipt(
                        channel=queued_payload.channel,
                        recipient_id=queued_payload.recipient_id,
                        recipient_contact=queued_payload.recipient_contact,
                        status="failed",
                        error="All DLQ retry attempts exhausted",
                        attempt_count=max_retries,
                    )
                )

        self._dlq = still_failed
        self.logger.info(
            "DLQ retry complete | succeeded=%d remaining=%d",
            len(receipts) - len(still_failed),
            len(still_failed),
        )
        return receipts

    async def log_notification(
        self,
        payload: NotificationInput,
        receipt: DeliveryReceipt,
    ) -> NotificationLog:
        """
        Persist a notification log record.

        In production replace the in-memory ``self._log`` list with a DB
        write (e.g. SQLAlchemy async session or Firestore).

        Args:
            payload: Original NotificationInput.
            receipt: DeliveryReceipt returned by the adapter.

        Returns:
            The created NotificationLog record.
        """
        log_entry = NotificationLog(
            notification_id=receipt.notification_id,
            channel=receipt.channel,
            recipient_id=payload.recipient_id,
            recipient_type=payload.recipient_type,
            subject=payload.subject,
            status=receipt.status,
            error=receipt.error,
        )
        self._log.append(log_entry)
        self.logger.debug(
            "Logged notification | id=%s status=%s",
            log_entry.notification_id,
            log_entry.status,
        )
        return log_entry

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _dispatch(
        self,
        payload: NotificationInput,
        subject: str,
        body: str,
    ) -> DeliveryReceipt:
        """
        Route the notification to the correct channel adapter.

        On failure, the original payload is added to the dead-letter queue.

        Args:
            payload: NotificationInput.
            subject: Final subject string (may be decorated by caller).
            body: Final body string.

        Returns:
            DeliveryReceipt.
        """
        adapter = self._adapters[payload.channel]

        try:
            receipt = await adapter.send(
                recipient_contact=payload.recipient_contact,
                subject=subject,
                body=body,
                metadata=payload.metadata,
            )
            receipt.recipient_id = payload.recipient_id
            self.logger.info(
                "Notification delivered | channel=%s id=%s status=%s",
                payload.channel,
                receipt.notification_id,
                receipt.status,
            )
            return receipt

        except Exception as exc:  # noqa: BLE001
            self.logger.error(
                "Adapter send failed | channel=%s id=%s error=%s",
                payload.channel,
                payload.recipient_id,
                exc,
            )
            # Enqueue to DLQ
            self._enqueue_dlq(payload)

            return DeliveryReceipt(
                channel=payload.channel,
                recipient_id=payload.recipient_id,
                recipient_contact=payload.recipient_contact,
                status="failed",
                error=str(exc),
            )

    def _enqueue_dlq(self, payload: NotificationInput) -> None:
        """
        Add a failed payload to the dead-letter queue.

        Evicts the oldest entry when the queue is at capacity.

        Args:
            payload: The notification that failed to deliver.
        """
        if len(self._dlq) >= self._max_dlq_size:
            evicted = self._dlq.pop(0)
            self.logger.warning(
                "DLQ at capacity (%d); evicted oldest entry for %s",
                self._max_dlq_size,
                evicted.recipient_id,
            )
        self._dlq.append(payload)
        self.logger.debug("Enqueued to DLQ | id=%s | dlq_size=%d", payload.recipient_id, len(self._dlq))

    # ------------------------------------------------------------------
    # Read-only accessors
    # ------------------------------------------------------------------

    def get_log(self) -> List[NotificationLog]:
        """Return a copy of the internal notification log."""
        return list(self._log)

    def get_dlq(self) -> List[NotificationInput]:
        """Return a copy of the dead-letter queue."""
        return list(self._dlq)
