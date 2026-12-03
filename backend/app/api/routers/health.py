"""Health/liveness endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_application
from app.api.schemas import HealthResponse
from app.application.container import Application

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(app: Application = Depends(get_application)) -> HealthResponse:
    """Liveness probe: confirms the process is up and reports the build version."""
    from app import __version__

    return HealthResponse(status="ok", version=__version__, uptime=app.uptime_stamp())
