"""Event-log endpoints (append-only audit trail, read-only)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.api.schemas import EventDescriptor
from app.platform import orm

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=list[EventDescriptor])
def list_events(
    trace_id: str | None = None,
    mission_id: str | None = None,
    event_type: str | None = None,
    limit: int = 100,
    session: Session = Depends(get_db),
) -> list[EventDescriptor]:
    """Query the append-only event log, newest first, with optional filters.

    Returns the *full* event envelope. The type filter matches the canonical
    event ``type`` column, never the payload contents.
    """
    stmt = select(orm.EventRow)
    if trace_id is not None:
        stmt = stmt.where(orm.EventRow.trace_id == trace_id)
    if mission_id is not None:
        stmt = stmt.where(orm.EventRow.mission_id == mission_id)
    if event_type is not None:
        stmt = stmt.where(orm.EventRow.type == event_type)
    stmt = stmt.order_by(orm.EventRow.timestamp.desc(), orm.EventRow.sequence.desc()).limit(
        max(1, min(limit, 1000))
    )
    rows = session.execute(stmt).scalars()
    return [
        EventDescriptor(
            event_id=row.event_id,
            trace_id=row.trace_id,
            sequence=row.sequence,
            type=row.type,
            source_subsystem=row.source_subsystem,
            source_component=row.source_component,
            mission_id=row.mission_id,
            severity=row.severity,
            payload=row.payload,
            timestamp=row.timestamp,
        )
        for row in rows
    ]
