"""
services/agent_service.py
=========================
AgentService – the central orchestration layer between FastAPI routes
and the underlying RescueNet AI agents.

Responsibilities:
  - Initialise the three agents with correct configuration.
  - Translate API-layer schemas into agent-layer models.
  - Translate agent results back into API-layer response models.
  - Raise HTTP-friendly exceptions on agent failures.
  - Expose a ``health_check()`` method that aggregates all agent health.

Design notes:
  - The service is instantiated *once* at application startup (via DI) and
    reused across all requests – it is safe for concurrent async access
    because all three agents are stateless per-request.
  - Stub channel adapters are used by default; swap for real adapters by
    injecting them at construction time (e.g. in the DI factory).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Literal, Optional

from backend.agents.base_agent import AgentConfig, AgentException
from backend.agents.food_analysis_agent import FoodAnalysisAgent, FoodAnalysisInput
from backend.agents.matching_agent import (
    MatchingAgent,
    MatchingInput,
    Receiver,
)
from backend.agents.notification_agent import (
    ChannelAdapter,
    NotificationAgent,
    NotificationInput,
    StubEmailAdapter,
    StubPushAdapter,
    StubSmsAdapter,
)
from backend.config import Settings
from backend.schemas.food import FoodAnalysisRequest, FoodAnalysisResponse
from backend.schemas.matching import MatchRequest, MatchResponse, MatchResultItem, ReceiverRequest
from backend.schemas.notification import (
    AgentHealthItem,
    HealthResponse,
    NotifyRequest,
    NotifyResponse,
)

logger = logging.getLogger("rescuenet.services.agent_service")


class AgentServiceError(Exception):
    """
    Raised by AgentService when an agent call fails.

    Carries an HTTP status code so that route handlers can respond
    with the correct status without importing FastAPI in the service layer.
    """

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.status_code = status_code


class AgentService:
    """
    Orchestration layer that wires together the three RescueNet AI agents.

    Args:
        settings: Validated application settings.
        email_adapter: Optional email channel adapter (defaults to StubEmailAdapter).
        sms_adapter: Optional SMS channel adapter (defaults to StubSmsAdapter).
        push_adapter: Optional push channel adapter (defaults to StubPushAdapter).
    """

    def __init__(
        self,
        settings: Settings,
        email_adapter: Optional[ChannelAdapter] = None,
        sms_adapter: Optional[ChannelAdapter] = None,
        push_adapter: Optional[ChannelAdapter] = None,
    ) -> None:
        self._settings = settings

        # ---- FoodAnalysisAgent ----
        self._food_agent = FoodAnalysisAgent(
            config=AgentConfig(
                agent_name="food-analysis",
                timeout_seconds=settings.food_agent_timeout,
                max_retries=settings.food_agent_retries,
                debug=settings.is_debug,
            ),
            min_safe_freshness=settings.food_agent_min_safe_freshness,
            min_safe_expiry_hours=settings.food_agent_min_safe_expiry_hours,
        )

        # ---- MatchingAgent ----
        self._matching_agent = MatchingAgent(
            config=AgentConfig(
                agent_name="matching",
                timeout_seconds=settings.matching_agent_timeout,
                max_retries=settings.matching_agent_retries,
                debug=settings.is_debug,
            )
        )

        # ---- NotificationAgent ----
        self._notification_agent = NotificationAgent(
            config=AgentConfig(
                agent_name="notification",
                timeout_seconds=settings.notification_agent_timeout,
                max_retries=settings.notification_agent_retries,
                debug=settings.is_debug,
            ),
            email_adapter=email_adapter or StubEmailAdapter(),
            sms_adapter=sms_adapter or StubSmsAdapter(),
            push_adapter=push_adapter or StubPushAdapter(),
            max_dlq_size=settings.notification_dlq_max_size,
        )

        logger.info(
            "AgentService initialised | env=%s food_timeout=%.1fs match_timeout=%.1fs notif_timeout=%.1fs",
            settings.environment,
            settings.food_agent_timeout,
            settings.matching_agent_timeout,
            settings.notification_agent_timeout,
        )

    # ------------------------------------------------------------------
    # Public service methods
    # ------------------------------------------------------------------

    async def analyze_food(self, request: FoodAnalysisRequest) -> FoodAnalysisResponse:
        """
        Analyse a food donation and return a structured safety assessment.

        Translates the API request model into the agent input model, calls
        ``FoodAnalysisAgent.run()``, then maps the agent output back to the
        API response model.

        Args:
            request: Validated FoodAnalysisRequest from the route handler.

        Returns:
            FoodAnalysisResponse with all assessment fields.

        Raises:
            AgentServiceError: When the agent fails or returns an error result.
        """
        logger.info("analyze_food called | description=%r", request.description[:60])

        agent_input = FoodAnalysisInput(
            description=request.description,
            storage_condition=request.storage_condition,
            donor_reported_expiry=request.donor_reported_expiry,
            quantity_kg=request.quantity_kg,
            image_metadata=request.image_metadata,
        )

        result = await self._food_agent.run(agent_input)

        if not result.success or result.data is None:
            logger.error("FoodAnalysisAgent failed | error=%s", result.error)
            raise AgentServiceError(
                f"Food analysis failed: {result.error}",
                status_code=500,
            )

        output = result.data  # FoodAnalysisOutput
        return FoodAnalysisResponse(
            food_type=output.food_type,
            expiry_hours=output.expiry_hours,
            freshness=output.freshness,
            confidence=output.confidence,
            safe=output.safe,
            analysis_notes=output.analysis_notes,
            analysed_at=output.analysed_at,
        )

    async def find_best_receivers(self, request: MatchRequest) -> MatchResponse:
        """
        Rank candidate receivers for a food donation.

        Translates the API request, calls ``MatchingAgent.run()``, and maps
        the ranked MatchResult list back to a MatchResponse.

        Args:
            request: Validated MatchRequest from the route handler.

        Returns:
            MatchResponse with ranked matches and filtering statistics.

        Raises:
            AgentServiceError: When the agent fails or returns an error result.
        """
        logger.info(
            "find_best_receivers called | donation_kg=%.1f candidates=%d",
            request.donation_kg,
            len(request.receivers),
        )

        agent_input = MatchingInput(
            donation_kg=request.donation_kg,
            donor_lat=request.donor_lat,
            donor_lon=request.donor_lon,
            food_type=request.food_type,
            expiry_hours=request.expiry_hours,
            receivers=[self._map_receiver(r) for r in request.receivers],
            max_distance_km=request.max_distance_km,
            top_n=request.top_n,
            score_weights=request.score_weights,
        )

        result = await self._matching_agent.run(agent_input)

        if not result.success or result.data is None:
            logger.error("MatchingAgent failed | error=%s", result.error)
            raise AgentServiceError(
                f"Matching failed: {result.error}",
                status_code=500,
            )

        match_results = result.data  # List[MatchResult]
        total = len(request.receivers)
        matched = len(match_results)

        return MatchResponse(
            matches=[
                MatchResultItem(
                    receiver_id=m.receiver_id,
                    receiver_name=m.receiver_name,
                    score=m.score,
                    distance_km=m.distance_km,
                    estimated_pickup=m.estimated_pickup,
                    distance_score=m.distance_score,
                    capacity_score=m.capacity_score,
                    urgency_score=m.urgency_score,
                    can_accept_food_type=m.can_accept_food_type,
                )
                for m in match_results
            ],
            total_candidates=total,
            filtered_count=total - matched,
        )

    async def notify_receiver(self, request: NotifyRequest) -> NotifyResponse:
        """
        Send a notification to a food receiver.

        Enforces ``recipient_type == "receiver"`` and delegates to
        ``NotificationAgent.run()``.

        Args:
            request: Validated NotifyRequest (recipient_type must be 'receiver').

        Returns:
            NotifyResponse with delivery receipt.

        Raises:
            AgentServiceError: When the agent fails or recipient_type is wrong.
        """
        if request.recipient_type != "receiver":
            raise AgentServiceError(
                "notify_receiver() requires recipient_type='receiver'",
                status_code=400,
            )
        return await self._send_notification(request)

    async def notify_donor(self, request: NotifyRequest) -> NotifyResponse:
        """
        Send a notification to a food donor.

        Enforces ``recipient_type == "donor"`` and delegates to
        ``NotificationAgent.run()``.

        Args:
            request: Validated NotifyRequest (recipient_type must be 'donor').

        Returns:
            NotifyResponse with delivery receipt.

        Raises:
            AgentServiceError: When the agent fails or recipient_type is wrong.
        """
        if request.recipient_type != "donor":
            raise AgentServiceError(
                "notify_donor() requires recipient_type='donor'",
                status_code=400,
            )
        return await self._send_notification(request)

    async def health_check(self) -> HealthResponse:
        """
        Aggregate health check across all three agents.

        Calls each agent's health_check() concurrently and assembles a
        HealthResponse with per-agent details and an overall status.

        Returns:
            HealthResponse with status 'ok', 'degraded', or 'unhealthy'.
        """
        import asyncio

        food_health, match_health, notif_health = await asyncio.gather(
            self._food_agent.health_check(),
            self._matching_agent.health_check(),
            self._notification_agent.health_check(),
            return_exceptions=True,
        )

        agents: Dict[str, AgentHealthItem] = {}

        def _to_item(name: str, result: Any) -> AgentHealthItem:
            if isinstance(result, Exception):
                return AgentHealthItem(
                    agent_name=name, healthy=False, message=str(result)
                )
            return AgentHealthItem(
                agent_name=result.agent_name,
                healthy=result.healthy,
                message=result.message,
                details=result.details,
                checked_at=result.checked_at,
            )

        agents["food-analysis"] = _to_item("food-analysis", food_health)
        agents["matching"] = _to_item("matching", match_health)
        agents["notification"] = _to_item("notification", notif_health)

        healthy_count = sum(1 for a in agents.values() if a.healthy)
        if healthy_count == 3:
            overall: Literal["ok", "degraded", "unhealthy"] = "ok"
        elif healthy_count > 0:
            overall = "degraded"
        else:
            overall = "unhealthy"

        return HealthResponse(
            status=overall,
            agents=agents,
            version=self._settings.app_version,
            environment=self._settings.environment,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _send_notification(self, request: NotifyRequest) -> NotifyResponse:
        """
        Shared notification dispatch used by both notify_receiver() and notify_donor().

        Args:
            request: Validated NotifyRequest.

        Returns:
            NotifyResponse.

        Raises:
            AgentServiceError: On agent failure.
        """
        logger.info(
            "_send_notification | channel=%s recipient_type=%s id=%s",
            request.channel,
            request.recipient_type,
            request.recipient_id,
        )

        agent_input = NotificationInput(
            channel=request.channel,
            recipient_type=request.recipient_type,
            recipient_id=request.recipient_id,
            recipient_contact=request.recipient_contact,
            subject=request.subject,
            body=request.body,
            priority=request.priority,
            metadata=request.metadata,
        )

        result = await self._notification_agent.run(agent_input)

        if not result.success or result.data is None:
            logger.error("NotificationAgent failed | error=%s", result.error)
            raise AgentServiceError(
                f"Notification failed: {result.error}",
                status_code=502,
            )

        receipt = result.data  # DeliveryReceipt
        return NotifyResponse(
            notification_id=receipt.notification_id,
            channel=receipt.channel,
            recipient_id=receipt.recipient_id,
            recipient_contact=receipt.recipient_contact,
            status=receipt.status,  # type: ignore[arg-type]
            provider_message_id=receipt.provider_message_id,
            error=receipt.error,
            sent_at=receipt.sent_at,
            attempt_count=receipt.attempt_count,
        )

    @staticmethod
    def _map_receiver(r: ReceiverRequest) -> Receiver:
        """Translate a ReceiverRequest API model to an agent-layer Receiver."""
        return Receiver(
            id=r.id,
            name=r.name,
            lat=r.lat,
            lon=r.lon,
            capacity_kg=r.capacity_kg,
            urgency_level=r.urgency_level,
            accepted_food_types=r.accepted_food_types,
            metadata=r.metadata,
        )
