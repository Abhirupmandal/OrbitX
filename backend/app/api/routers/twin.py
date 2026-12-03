"""Digital Twin API endpoints (Phase 2 §11).

Read-mostly surface over the deterministic :class:`TwinService`. The API never
invents autonomous decisions, safety outcomes, or telemetry (AGENTS.md §8): every
response traces to authoritative twin state or a recorded event.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_twin_service
from app.api.schemas import (
    ReplayRequest,
    SnapshotRequest,
    TelemetryPacket,
    TwinSummary,
)
from app.application.twin_service import TwinService
from app.domain.twin import ActiveFault, Deviation, HealthReport, SnapshotRef, TelemetryQualityAssessment
from app.platform.errors import NotFoundError, ValidationFailure

router = APIRouter(prefix="/twin", tags=["twin"])


def _twin_or_404(service: TwinService, spacecraft_id: str) -> None:
    """Ensure a twin exists for ``spacecraft_id`` (lazily creates the baseline)."""
    if not service.has_twin(spacecraft_id):
        service.engine_for(spacecraft_id)  # creates the deterministic baseline


# --- state / summary -------------------------------------------------------- #
@router.get("/{spacecraft_id}", response_model=TwinSummary)
def twin_summary(
    spacecraft_id: str,
    service: TwinService = Depends(get_twin_service),
) -> TwinSummary:
    """Return a concise authoritative view of the current twin."""
    _twin_or_404(service, spacecraft_id)
    twin = service.current(spacecraft_id)
    return TwinSummary(
        spacecraft_id=twin.spacecraft_id,
        version=twin.version,
        mode=twin.mode.value,
        sim_time_s=twin.sim_time_s,
        timestamp=twin.timestamp,
        last_telemetry_id=twin.last_telemetry_id,
        telemetry_quality=twin.telemetry_quality.verdict.value if twin.telemetry_quality else None,
        overall_health=service.overall_health(spacecraft_id).value,
        active_faults=len(service.active_faults(spacecraft_id)),
        deviation_count=len(service.deviations(spacecraft_id)),
        snapshot_count=len(service.snapshots(spacecraft_id)),
    )


@router.get("/{spacecraft_id}/state", response_model=dict)
def twin_state(
    spacecraft_id: str,
    service: TwinService = Depends(get_twin_service),
) -> dict:
    """Return the full authoritative twin state (machine-readable)."""
    _twin_or_404(service, spacecraft_id)
    return service.current(spacecraft_id).model_dump(mode="json")


# --- telemetry --------------------------------------------------------------- #
@router.post("/{spacecraft_id}/ingest", response_model=TelemetryQualityAssessment)
def ingest_telemetry(
    spacecraft_id: str,
    packet: TelemetryPacket,
    service: TwinService = Depends(get_twin_service),
) -> TelemetryQualityAssessment:
    """Ingest one telemetry packet (quality-gated; observation, never authority)."""
    _twin_or_404(service, spacecraft_id)
    try:
        return service.ingest(
            spacecraft_id,
            measurements=packet.measurements,
            timestamp=packet.timestamp,
            sequence=packet.sequence,
        )
    except ValidationFailure as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- health / faults / deviations -------------------------------------------- #
@router.get("/{spacecraft_id}/health", response_model=dict[str, HealthReport])
def twin_health(
    spacecraft_id: str,
    service: TwinService = Depends(get_twin_service),
) -> dict[str, HealthReport]:
    """Return the deterministic per-subsystem health of the twin."""
    _twin_or_404(service, spacecraft_id)
    return service.health(spacecraft_id)


@router.get("/{spacecraft_id}/faults", response_model=list[ActiveFault])
def twin_faults(
    spacecraft_id: str,
    service: TwinService = Depends(get_twin_service),
) -> list[ActiveFault]:
    """Return the active (unresolved) deterministic faults."""
    _twin_or_404(service, spacecraft_id)
    return service.active_faults(spacecraft_id)


@router.get("/{spacecraft_id}/deviations", response_model=list[Deviation])
def twin_deviations(
    spacecraft_id: str,
    service: TwinService = Depends(get_twin_service),
) -> list[Deviation]:
    """Return the detected deterministic deviations (deduplicated by kind)."""
    _twin_or_404(service, spacecraft_id)
    return service.deviations(spacecraft_id)


# --- snapshots / replay ------------------------------------------------------- #
@router.get("/{spacecraft_id}/snapshots", response_model=list[SnapshotRef])
def list_snapshots(
    spacecraft_id: str,
    service: TwinService = Depends(get_twin_service),
) -> list[SnapshotRef]:
    """Return the immutable, ordered snapshot history."""
    _twin_or_404(service, spacecraft_id)
    return service.snapshots(spacecraft_id)


@router.post("/{spacecraft_id}/snapshots", response_model=SnapshotRef)
def create_snapshot(
    spacecraft_id: str,
    request: SnapshotRequest,
    service: TwinService = Depends(get_twin_service),
) -> SnapshotRef:
    """Create an immutable snapshot of the current twin state."""
    _twin_or_404(service, spacecraft_id)
    return service.create_snapshot(spacecraft_id, timestamp=request.timestamp)


@router.post("/{spacecraft_id}/replay", response_model=dict)
def replay(
    spacecraft_id: str,
    request: ReplayRequest,
    service: TwinService = Depends(get_twin_service),
) -> dict:
    """Deterministically reconstruct the twin at simulation time ``to_s``."""
    _twin_or_404(service, spacecraft_id)
    twin = service.current(spacecraft_id)
    try:
        from app.twin import snapshots

        return snapshots.reconstruct_at(twin, request.to_s)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
