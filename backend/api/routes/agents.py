"""
api/routes/agents.py
====================
FastAPI router for all AI-agent endpoints.

Endpoints
---------
POST  /agents/analyze-food   – Analyse a food donation
POST  /agents/match          – Rank receivers for a donation
POST  /agents/notify         – Send a notification to a donor or receiver
GET   /agents/health         – Aggregate health check for all agents

All routes:
  - Are fully async.
  - Use structured logging with a per-request ID.
  - Return consistent JSON error envelopes on 4xx / 5xx.
  - Document request / response bodies via OpenAPI schema examples.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from backend.dependencies.agents import AgentServiceDep
from backend.schemas.food import ErrorResponse, FoodAnalysisRequest, FoodAnalysisResponse
from backend.schemas.matching import MatchRequest, MatchResponse
from backend.schemas.notification import HealthResponse, NotifyRequest, NotifyResponse
from backend.services.agent_service import AgentServiceError

logger = logging.getLogger("rescuenet.api.routes.agents")

router = APIRouter(
    prefix="/agents",
    tags=["AI Agents"],
    responses={
        422: {"description": "Validation Error", "model": ErrorResponse},
        500: {"description": "Internal Server Error", "model": ErrorResponse},
    },
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _request_id(request: Request) -> str:
    """Return the X-Request-ID header value or generate a new UUID."""
    return request.headers.get("X-Request-ID", str(uuid.uuid4()))


def _error_response(
    request: Request,
    status_code: int,
    detail: str,
    error_code: str | None = None,
) -> JSONResponse:
    """Build a consistent JSON error response."""
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(
            detail=detail,
            error_code=error_code,
            request_id=_request_id(request),
        ).model_dump(),
    )


# ---------------------------------------------------------------------------
# POST /agents/analyze-food
# ---------------------------------------------------------------------------


@router.post(
    "/analyze-food",
    response_model=FoodAnalysisResponse,
    status_code=status.HTTP_200_OK,
    summary="Analyse a food donation",
    description=(
        "Submit a food item description and receive an AI-powered assessment "
        "of its type, remaining shelf-life, freshness score, confidence, and "
        "whether it is safe for redistribution."
    ),
    responses={
        200: {"description": "Successful food analysis", "model": FoodAnalysisResponse},
        400: {"description": "Invalid request body", "model": ErrorResponse},
        500: {"description": "Agent execution error", "model": ErrorResponse},
    },
)
async def analyze_food(
    body: FoodAnalysisRequest,
    service: AgentServiceDep,
    request: Request,
) -> FoodAnalysisResponse:
    """
    Analyse a food donation description.

    The agent classifies the food, estimates remaining shelf-life,
    computes freshness and confidence scores, and decides whether the
    item is safe to redistribute.

    Args:
        body: FoodAnalysisRequest with description and optional metadata.
        service: Injected AgentService instance.
        request: FastAPI Request (used for request-ID extraction).

    Returns:
        FoodAnalysisResponse with the full assessment.
    """
    req_id = _request_id(request)
    logger.info(
        "POST /analyze-food | req_id=%s description=%r",
        req_id,
        body.description[:60],
    )

    try:
        response = await service.analyze_food(body)
        logger.info("POST /analyze-food | req_id=%s food_type=%s safe=%s", req_id, response.food_type, response.safe)
        return response

    except AgentServiceError as exc:
        logger.error("POST /analyze-food | req_id=%s error=%s", req_id, exc)
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc

    except Exception as exc:  # noqa: BLE001
        logger.exception("POST /analyze-food | req_id=%s unexpected error", req_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unexpected error during food analysis: {exc}",
        ) from exc


# ---------------------------------------------------------------------------
# POST /agents/match
# ---------------------------------------------------------------------------


@router.post(
    "/match",
    response_model=MatchResponse,
    status_code=status.HTTP_200_OK,
    summary="Match a donation to receivers",
    description=(
        "Rank a pool of candidate receivers for a specific food donation using "
        "a weighted scoring model based on proximity, capacity, and urgency."
    ),
    responses={
        200: {"description": "Ranked receiver list", "model": MatchResponse},
        400: {"description": "Invalid request body", "model": ErrorResponse},
        500: {"description": "Agent execution error", "model": ErrorResponse},
    },
)
async def match_receivers(
    body: MatchRequest,
    service: AgentServiceDep,
    request: Request,
) -> MatchResponse:
    """
    Rank candidate receivers for a food donation.

    Each receiver is scored across three dimensions (distance, capacity,
    urgency) using configurable weights and the top-N are returned.

    Args:
        body: MatchRequest with donation details and receiver list.
        service: Injected AgentService instance.
        request: FastAPI Request.

    Returns:
        MatchResponse with a ranked list of receivers.
    """
    req_id = _request_id(request)
    logger.info(
        "POST /match | req_id=%s donation_kg=%.1f candidates=%d",
        req_id,
        body.donation_kg,
        len(body.receivers),
    )

    try:
        response = await service.find_best_receivers(body)
        logger.info(
            "POST /match | req_id=%s matched=%d filtered=%d",
            req_id,
            len(response.matches),
            response.filtered_count,
        )
        return response

    except AgentServiceError as exc:
        logger.error("POST /match | req_id=%s error=%s", req_id, exc)
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc

    except Exception as exc:  # noqa: BLE001
        logger.exception("POST /match | req_id=%s unexpected error", req_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unexpected error during matching: {exc}",
        ) from exc


# ---------------------------------------------------------------------------
# POST /agents/notify
# ---------------------------------------------------------------------------


@router.post(
    "/notify",
    response_model=NotifyResponse,
    status_code=status.HTTP_200_OK,
    summary="Send a notification",
    description=(
        "Deliver a notification to a food donor or receiver via Email, SMS, "
        "or Push.  Failed deliveries are queued in a dead-letter queue for retry."
    ),
    responses={
        200: {"description": "Notification sent (or queued)", "model": NotifyResponse},
        400: {"description": "Invalid request body or channel not configured", "model": ErrorResponse},
        502: {"description": "Channel adapter error", "model": ErrorResponse},
    },
)
async def send_notification(
    body: NotifyRequest,
    service: AgentServiceDep,
    request: Request,
) -> NotifyResponse:
    """
    Send a notification to a donor or receiver.

    Routes to the appropriate AgentService method based on ``recipient_type``
    and returns a delivery receipt.

    Args:
        body: NotifyRequest with channel, recipient, subject, and body.
        service: Injected AgentService instance.
        request: FastAPI Request.

    Returns:
        NotifyResponse with delivery status and provider message ID.
    """
    req_id = _request_id(request)
    logger.info(
        "POST /notify | req_id=%s channel=%s type=%s id=%s",
        req_id,
        body.channel,
        body.recipient_type,
        body.recipient_id,
    )

    try:
        if body.recipient_type == "receiver":
            response = await service.notify_receiver(body)
        else:
            response = await service.notify_donor(body)

        logger.info(
            "POST /notify | req_id=%s notif_id=%s status=%s",
            req_id,
            response.notification_id,
            response.status,
        )
        return response

    except AgentServiceError as exc:
        logger.error("POST /notify | req_id=%s error=%s", req_id, exc)
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc

    except Exception as exc:  # noqa: BLE001
        logger.exception("POST /notify | req_id=%s unexpected error", req_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unexpected error during notification: {exc}",
        ) from exc


# ---------------------------------------------------------------------------
# GET /agents/health
# ---------------------------------------------------------------------------


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Agent health check",
    description=(
        "Returns the health status of all three AI agents (FoodAnalysis, "
        "Matching, Notification).  An overall status of 'ok', 'degraded', "
        "or 'unhealthy' is derived from the individual agent statuses."
    ),
    responses={
        200: {"description": "Health check results", "model": HealthResponse},
    },
)
async def health_check(
    service: AgentServiceDep,
    request: Request,
) -> HealthResponse:
    """
    Aggregate health check for all AI agents.

    Runs each agent's ``health_check()`` concurrently and returns a
    HealthResponse indicating whether the system is fully operational.

    Args:
        service: Injected AgentService instance.
        request: FastAPI Request.

    Returns:
        HealthResponse with per-agent status and overall system status.
    """
    req_id = _request_id(request)
    logger.info("GET /health | req_id=%s", req_id)

    try:
        response = await service.health_check()
        logger.info("GET /health | req_id=%s status=%s", req_id, response.status)
        return response

    except Exception as exc:  # noqa: BLE001
        logger.exception("GET /health | req_id=%s unexpected error", req_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Health check failed: {exc}",
        ) from exc
