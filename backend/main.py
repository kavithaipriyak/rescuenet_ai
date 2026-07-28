"""
main.py
=======
RescueNet AI – FastAPI application entry point.

This module:
  1. Creates the FastAPI application with full OpenAPI metadata.
  2. Registers the CORS middleware.
  3. Registers global exception handlers.
  4. Manages the AgentService lifecycle via the ``lifespan`` context manager.
  5. Mounts all API routers under the configured prefix.
  6. Exposes a root health probe at GET /.

Run with uvicorn::

    uvicorn backend.main:app --reload

Or directly::

    python -m backend.main
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import uvicorn
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from backend.api.routes import agents as agents_router
from backend.api.routes import donation as donation_router
from backend.api.routes import auth as auth_router
from backend.api.routes import food_intake as food_intake_router
from backend.api.routes import food_safety as food_safety_router
from backend.api.routes import demand as demand_router
from backend.config import get_settings
from backend.database.database import close_engine
from backend.database.init_db import create_tables
from backend.services.agent_service import AgentService, AgentServiceError

# ---------------------------------------------------------------------------
# Module-level logger (settings configure_logging() called inside get_settings)
# ---------------------------------------------------------------------------

settings = get_settings()
logger = logging.getLogger("rescuenet.main")


# ---------------------------------------------------------------------------
# Lifespan – startup / shutdown
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    FastAPI lifespan context manager.

    Startup:
      - Instantiate the AgentService (which initialises all three agents).
      - Attach it to ``app.state`` for use by the DI layer.

    Shutdown:
      - Log graceful shutdown.  No teardown needed for stateless agents.
    """
    logger.info("RescueNet AI backend starting up | env=%s", settings.environment)

    # Initialise DB tables (dev convenience – use Alembic in production)
    try:
        await create_tables()
    except Exception as exc:
        logger.warning("DB table creation skipped (no DB?) | error=%s", exc)

    # Initialise the AgentService once and attach to app state
    app.state.agent_service = AgentService(settings=settings)
    logger.info("AgentService ready and attached to app.state")

    yield  # ← application is running

    logger.info("RescueNet AI backend shutting down gracefully")
    await close_engine()


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------


def create_app() -> FastAPI:
    """
    Construct and configure the FastAPI application.

    Returns:
        Fully configured :class:`FastAPI` instance.
    """
    _settings = get_settings()

    app = FastAPI(
        title=_settings.app_name,
        version=_settings.app_version,
        description=(
            "RescueNet AI – Intelligent food donation redistribution platform.\n\n"
            "**AI Agents** (individual endpoints):\n"
            "- **FoodAnalysisAgent** – classifies donations and assesses safety\n"
            "- **MatchingAgent** – ranks receivers by proximity, capacity, and urgency\n"
            "- **NotificationAgent** – delivers Email / SMS / Push notifications\n\n"
            "**Orchestration** (single end-to-end endpoint):\n"
            "- **POST /donation/process** – runs all three agents in sequence and "
            "returns the complete workflow result\n"
        ),
        contact={
            "name": "RescueNet AI Team",
            "url": "https://github.com/rescuenet-ai",
        },
        license_info={"name": "MIT"},
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    # ----------------------------------------------------------------
    # CORS middleware
    # ----------------------------------------------------------------
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ----------------------------------------------------------------
    # Request-timing middleware
    # ----------------------------------------------------------------

    @app.middleware("http")
    async def add_timing_header(request: Request, call_next: Any) -> Any:
        """Inject X-Process-Time-Ms and X-Request-ID headers on every response."""
        start = time.perf_counter()
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))

        response = await call_next(request)

        elapsed_ms = (time.perf_counter() - start) * 1_000
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        response.headers["X-Request-ID"] = request_id
        return response

    # ----------------------------------------------------------------
    # Global exception handlers
    # ----------------------------------------------------------------

    @app.exception_handler(AgentServiceError)
    async def agent_service_error_handler(
        request: Request, exc: AgentServiceError
    ) -> JSONResponse:
        logger.error("AgentServiceError | path=%s error=%s", request.url.path, exc)
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": str(exc), "error_code": "AGENT_SERVICE_ERROR"},
        )

    @app.exception_handler(ValidationError)
    async def pydantic_validation_error_handler(
        request: Request, exc: ValidationError
    ) -> JSONResponse:
        logger.warning("ValidationError | path=%s errors=%s", request.url.path, exc.errors())
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": "Request body validation failed",
                "errors": exc.errors(),
            },
        )

    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        # Detect DB connectivity problems and surface them clearly
        exc_name = type(exc).__name__
        exc_str = str(exc)
        is_db_error = any(kw in exc_str.lower() for kw in [
            "connection refused", "password authentication",
            "could not connect", "connection was closed",
            "asyncpg", "ssl connection", "no pg_hba.conf entry",
        ]) or "OperationalError" in exc_name or "InterfaceError" in exc_name

        if is_db_error:
            logger.error(
                "Database unavailable | path=%s error=%s",
                request.url.path, exc_str[:200],
            )
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "Database is unavailable. Start PostgreSQL and set RESCUENET_DATABASE_URL.",
                    "error_code": "DB_UNAVAILABLE",
                    "hint": "Run: docker-compose up -d postgres  or set RESCUENET_DATABASE_URL in .env",
                },
            )

        logger.exception("Unhandled exception | path=%s type=%s", request.url.path, exc_name)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected error occurred. Please try again later."},
        )

    # ----------------------------------------------------------------
    # Root probe
    # ----------------------------------------------------------------

    @app.get(
        "/",
        tags=["System"],
        summary="Root health probe",
        description="Returns a simple JSON confirming the application is running.",
        response_description="Application metadata",
    )
    async def root() -> dict:
        return {
            "app": _settings.app_name,
            "version": _settings.app_version,
            "environment": _settings.environment,
            "status": "running",
            "docs": "/docs",
        }

    # ----------------------------------------------------------------
    # Routers
    # ----------------------------------------------------------------

    app.include_router(
        agents_router.router,
        prefix=_settings.api_prefix,
    )

    app.include_router(
        donation_router.router,
        prefix=_settings.api_prefix,
    )

    app.include_router(
        auth_router.router,
        prefix=_settings.api_prefix,
    )

    app.include_router(
        food_intake_router.router,
        prefix=_settings.api_prefix,
    )

    app.include_router(
        food_safety_router.router,
        prefix=_settings.api_prefix,
    )

    app.include_router(
        demand_router.router,
        prefix=_settings.api_prefix,
    )

    logger.info(
        "Routes registered | prefix=%s /agents /donation /auth /donation(intake) /food-safety /predict-demand",
        _settings.api_prefix,
    )

    return app


# ---------------------------------------------------------------------------
# Application singleton
# ---------------------------------------------------------------------------

app = create_app()


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.environment == "development",
        log_level=settings.log_level.lower(),
    )
