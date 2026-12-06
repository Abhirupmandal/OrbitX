"""FastAPI application factory and ASGI entry point.

Run locally (from ``backend/``):

    py -3.12 -m uvicorn app.api.main:app --reload --port 8000

The API is a thin, read-mostly surface over the deterministic backend. It never
invents autonomous decisions, safety outcomes, or telemetry (AGENTS.md §8): every
field it returns traces to authoritative backend state or a recorded event.

Database tables are created on startup via ``Base.metadata.create_all`` for local
development convenience; production uses the Alembic migrations under
``backend/alembic`` (see docs/TECHNOLOGY_DECISIONS.md).
"""
from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.errors import install_exception_handlers
from app.api.routers import (
    agents,
    ai,
    approvals,
    auth,
    events,
    health,
    intelligence,
    missions,
    models,
    orchestration,
    scenarios,
    simulation,
    tools,
    twin,
)
from app.platform.config import get_settings
from app.platform.db import get_engine, get_session_factory
from app.platform.logging import configure_logging, get_logger
from app.platform.orm import Base
from app.security.auth import validate_security_config

_log = get_logger("orbitx.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown: validate security config, configure logging, and ensure schema."""
    settings = get_settings()
    configure_logging(settings.log_level)
    validate_security_config(settings)
    workers = int(os.environ.get("WEB_CONCURRENCY", "1") or "1")
    if workers > 1:
        _log.warning(
            "WEB_CONCURRENCY=%s detected; TwinService uses process-local state, single-worker deployment is required",
            workers,
        )
    Base.metadata.create_all(bind=get_engine(settings))
    from app.ai.routing import GlobalResourceReservationManager

    recovered = GlobalResourceReservationManager(
        session_factory=get_session_factory(settings)
    ).recover_stale_process_leases()
    if recovered:
        _log.info("recovered %s stale global resource reservations on startup", recovered)
    _log.info("orbit-x api started (env=%s, version=%s)", settings.env, __version__)
    yield
    _log.info("orbit-x api stopped")


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title="ORBIT-X Backend API",
        version=__version__,
        description=(
            "Deterministic backend foundation for ORBIT-X (Phase 1). "
            "Read-mostly HTTP surface over simulation, safety gate, agents, and experiments."
        ),
        lifespan=lifespan,
    )
    install_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(approvals.router)
    app.include_router(tools.router)
    app.include_router(agents.router)
    app.include_router(ai.router)
    app.include_router(orchestration.router)
    app.include_router(models.router)
    app.include_router(scenarios.router)
    app.include_router(simulation.router)
    app.include_router(missions.router)
    app.include_router(events.router)
    app.include_router(twin.router)
    app.include_router(intelligence.router)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "name": "orbit-x-backend",
            "version": __version__,
            "docs": "/docs",
            "env": settings.env,
        }

    return app


app = create_app()
