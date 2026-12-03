"""Event-log endpoints (append-only audit trail, read-only)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_application, get_db
from app.api.schemas import EventDescriptor
from app.platform import orm
from app.platform.db import get_session_factory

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


@router.websocket("/ws")
async def stream_events(websocket: WebSocket) -> None:
    """Stream authoritative backend events over WebSocket (FRONTEND_DESIGN.md §4)."""
    await websocket.accept()
    seen_ids: set[str] = set()
    factory = get_session_factory(get_application().settings)
    try:
        while True:
            with factory() as session:
                stmt = (
                    select(orm.EventRow)
                    .order_by(orm.EventRow.timestamp.asc(), orm.EventRow.sequence.asc())
                    .limit(200)
                )
                rows = list(session.execute(stmt).scalars())
            for row in rows:
                if row.event_id in seen_ids:
                    continue
                seen_ids.add(row.event_id)
                await websocket.send_json(
                    {
                        "event_id": row.event_id,
                        "trace_id": row.trace_id,
                        "sequence": row.sequence,
                        "type": row.type,
                        "source_subsystem": row.source_subsystem,
                        "source_component": row.source_component,
                        "mission_id": row.mission_id,
                        "severity": row.severity,
                        "payload": row.payload,
                        "timestamp": row.timestamp,
                    }
                )
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        return
