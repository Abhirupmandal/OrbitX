"""API routers (one module per resource area)."""
from __future__ import annotations

from app.api.routers import (
    agents,
    events,
    health,
    intelligence,
    missions,
    scenarios,
    simulation,
    tools,
    twin,
)

__all__ = [
    "agents",
    "events",
    "health",
    "intelligence",
    "missions",
    "scenarios",
    "simulation",
    "tools",
    "twin",
]
