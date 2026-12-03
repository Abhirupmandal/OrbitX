"""Telemetry intelligence API endpoints (Phase 3 §27).

A strictly read-only, analysis-only surface over persisted intelligence artifacts
(anomalies, correlations, incidents, runs, benchmarks). Per AGENTS.md §8, every
field returned traces to a persisted authoritative intelligence row — the API never
invents an anomaly, incident, correlation, or priority.

Nothing in this module can execute a command or mutate spacecraft state: the
endpoints are pure queries over the intelligence persistence tables.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.domain.enums import AnomalyClass, CorrelationKind, IncidentStatus, Priority, Severity
from app.intelligence.models import AnomalySignal, BenchmarkRecord, Correlation, Incident, IntelligenceRun
from app.intelligence.repository import IntelligenceRepository

router = APIRouter(prefix="/intelligence", tags=["intelligence"])

#: Intelligence incident lifecycle statuses that constitute an *active* alert.
_ACTIVE_STATUSES = (IncidentStatus.OPEN.value, IncidentStatus.INVESTIGATING.value, IncidentStatus.CONTAINED.value)


def _repository(session: Session) -> IntelligenceRepository:
    return IntelligenceRepository(session)


# --- anomalies -------------------------------------------------------------- #
@router.get("/anomalies", response_model=list[AnomalySignal])
def list_anomalies(
    spacecraft_id: str | None = Query(default=None),
    subsystem: str | None = Query(default=None),
    severity: Severity | None = Query(default=None),
    anomaly_class: AnomalyClass | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[AnomalySignal]:
    """Return persisted anomalies matching the supplied filters (deterministic order)."""
    rows = _repository(session).anomalies(
        spacecraft_id=spacecraft_id,
        subsystem=subsystem,
        severity=severity.value if severity else None,
        anomaly_class=anomaly_class.value if anomaly_class else None,
    )
    return [AnomalySignal.model_validate(row.payload) for row in rows]


# --- correlations ----------------------------------------------------------- #
@router.get("/correlations", response_model=list[Correlation])
def list_correlations(
    spacecraft_id: str | None = Query(default=None),
    kind: CorrelationKind | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[Correlation]:
    """Return persisted anomaly correlations (association, never causation)."""
    rows = _repository(session).correlations(
        spacecraft_id=spacecraft_id,
        kind=kind.value if kind else None,
    )
    return [Correlation.model_validate(row.payload) for row in rows]


# --- incidents -------------------------------------------------------------- #
@router.get("/incidents", response_model=list[Incident])
def list_incidents(
    spacecraft_id: str | None = Query(default=None),
    status: IncidentStatus | None = Query(default=None),
    severity: Severity | None = Query(default=None),
    priority_level: Priority | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[Incident]:
    """Return persisted incidents matching the supplied filters."""
    rows = _repository(session).incidents(
        spacecraft_id=spacecraft_id,
        status=status.value if status else None,
        severity=severity.value if severity else None,
        priority_level=priority_level.value if priority_level else None,
    )
    return [Incident.model_validate(row.payload) for row in rows]


@router.get("/incidents/{incident_id}", response_model=Incident)
def get_incident(incident_id: str, session: Session = Depends(get_db)) -> Incident:
    """Return one persisted incident by id."""
    row = _repository(session).get_incident(incident_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"incident {incident_id!r} not found")
    return Incident.model_validate(row.payload)


# --- alerts (prioritized active incidents) ---------------------------------- #
@router.get("/alerts", response_model=list[Incident])
def list_alerts(
    spacecraft_id: str | None = Query(default=None),
    min_priority: Priority | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[Incident]:
    """Return active incidents ordered by deterministic priority (highest first).

    ``min_priority`` filters by the computed operational priority level; the
    ordering is by ``priority.score`` descending with an id tie-break, so the
    result is stable and reproducible.
    """
    repository = _repository(session)
    rows = [
        row
        for status in _ACTIVE_STATUSES
        for row in repository.incidents(spacecraft_id=spacecraft_id, status=status)
    ]
    incidents = [Incident.model_validate(row.payload) for row in rows]
    if min_priority is not None:
        threshold = _PRIORITY_ORDER[min_priority]
        incidents = [i for i in incidents if _PRIORITY_ORDER[i.priority.level] >= threshold]
    incidents.sort(key=lambda i: (-i.priority.score, i.incident_id))
    return incidents


# --- runs ------------------------------------------------------------------- #
@router.get("/runs", response_model=list[IntelligenceRun])
def list_runs(
    spacecraft_id: str | None = Query(default=None),
    scenario: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[IntelligenceRun]:
    """Return persisted intelligence run records matching the filters."""
    rows = _repository(session).runs(spacecraft_id=spacecraft_id, scenario=scenario)
    return [IntelligenceRun.model_validate(row.payload) for row in rows]


@router.get("/runs/{run_id}", response_model=IntelligenceRun)
def get_run(run_id: str, session: Session = Depends(get_db)) -> IntelligenceRun:
    """Return one persisted intelligence run by id."""
    row = _repository(session).get_run(run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"run {run_id!r} not found")
    return IntelligenceRun.model_validate(row.payload)


# --- benchmarks ------------------------------------------------------------- #
@router.get("/benchmarks", response_model=list[BenchmarkRecord])
def list_benchmarks(
    scenario: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[BenchmarkRecord]:
    """Return persisted reproducible benchmark records matching the filter."""
    rows = _repository(session).benchmarks(scenario=scenario)
    return [BenchmarkRecord.model_validate(row.payload) for row in rows]


#: Total ordering of operational priority levels (lowest -> highest).
_PRIORITY_ORDER: dict[Priority, int] = {
    Priority.LOW: 0,
    Priority.NORMAL: 1,
    Priority.HIGH: 2,
    Priority.CRITICAL: 3,
}

__all__ = ["router"]
