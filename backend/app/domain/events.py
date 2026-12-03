"""Canonical event model (docs/EVENT_MODEL.md §2–3)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import EventSeverity, EventSubsystem, EventType


class EventSource(BaseModel):
    """Identifies the emitting component."""

    model_config = ConfigDict(extra="forbid")

    subsystem: EventSubsystem
    component: str = "core"


class Event(BaseModel):
    """An immutable, typed fact appended to the event log."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    trace_id: str
    sequence: int = Field(ge=0)
    type: EventType
    source: EventSource
    mission_id: str | None = None
    severity: EventSeverity = EventSeverity.INFO
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: str
