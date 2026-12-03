"""Event bus: typed, ordered, append-only emission and persistence.

The bus assigns ``event_id`` and a monotonic ``sequence`` per ``trace_id``,
persists the event, and records it in an in-memory buffer so that a completed
mission can be reconstructed and streamed later. Agents never write events
directly; subsystems emit through this bus.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.domain.enums import EventSeverity, EventSubsystem, EventType
from app.domain.events import Event, EventSource
from app.platform import orm
from app.platform.ids import new_ulid


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with ``Z``."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class EventBus:
    """Collects and persists events for one mission run (trace)."""

    trace_id: str
    session: Session | None = None
    persist: bool = True
    _sequence: int = 0
    _buffer: list[Event] = field(default_factory=list)

    def emit(
        self,
        event_type: EventType,
        *,
        subsystem: EventSubsystem,
        component: str = "core",
        mission_id: str | None = None,
        severity: EventSeverity = EventSeverity.INFO,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        """Create, persist, and return a new event."""
        event = Event(
            event_id=new_ulid(),
            trace_id=self.trace_id,
            sequence=self._sequence,
            type=event_type,
            source=EventSource(subsystem=subsystem, component=component),
            mission_id=mission_id,
            severity=severity,
            payload=payload or {},
            timestamp=utc_now_iso(),
        )
        self._sequence += 1
        self._buffer.append(event)
        if self.persist and self.session is not None:
            self.session.add(
                orm.EventRow(
                    event_id=event.event_id,
                    trace_id=event.trace_id,
                    sequence=event.sequence,
                    type=event.type.value,
                    source_subsystem=event.source.subsystem.value,
                    source_component=event.source.component,
                    mission_id=event.mission_id,
                    severity=event.severity.value,
                    payload=event.payload,
                    timestamp=event.timestamp,
                )
            )
        return event

    def events(self) -> list[Event]:
        """Return a copy of the emitted events (ordered)."""
        return list(self._buffer)
