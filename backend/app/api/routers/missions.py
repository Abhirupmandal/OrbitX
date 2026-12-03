"""Mission record endpoints (read-only over persisted missions)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.platform import orm

router = APIRouter(prefix="/missions", tags=["missions"])


@router.get("", response_model=list[dict[str, Any]])
def list_missions(limit: int = 50, session: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Return the most recent persisted missions (newest first)."""
    rows = session.execute(
        select(orm.MissionRow).order_by(orm.MissionRow.created_at.desc()).limit(max(1, min(limit, 500)))
    ).scalars()
    return [row.payload for row in rows]


@router.get("/{mission_id}", response_model=dict[str, Any])
def get_mission(mission_id: str, session: Session = Depends(get_db)) -> dict[str, Any]:
    """Return one persisted mission by id, or 404 if unknown."""
    row = session.get(orm.MissionRow, mission_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"unknown mission '{mission_id}'")
    return row.payload
