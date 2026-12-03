"""Immutable, versioned twin snapshots and deterministic replay (Phase 2 §16, §17).

Snapshots capture the twin state at a point in time: the full state, the
sim-time, a monotonic version/sequence, the typed provenance, and a reference to
the ``SNAPSHOT_CREATED`` event. They are append-only and are used to reconstruct
state at T1/T2/T3 and to replay from an initial state plus a sequence of events.

Replay is deterministic: given the same initial snapshot and the same ordered
telemetry/event stream, reconstruction yields exactly the same twin state. No
wall-clock time participates in reconstruction.
"""
from __future__ import annotations

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import StateProvenance, UpdateKind
from app.domain.twin import Provenance, SnapshotRef
from app.platform.errors import NotFoundError
from app.twin import updates


def create_snapshot(
    twin: DigitalTwin,
    *,
    snapshot_id: str,
    timestamp: str,
    event_id: str | None = None,
    provenance: Provenance | None = None,
) -> tuple[DigitalTwin, SnapshotRef]:
    """Create an immutable snapshot of ``twin`` and return ``(twin, snapshot)``.

    The returned twin has the snapshot appended to its ordered history; the
    snapshot itself is a deep, immutable copy of the state.
    """
    snapshot = SnapshotRef(
        snapshot_id=snapshot_id,
        spacecraft_id=twin.spacecraft_id,
        version=twin.version,
        timestamp=timestamp,
        sim_time_s=twin.sim_time_s,
        provenance=provenance
        or Provenance(
            kind=StateProvenance.TWIN,
            source=f"snapshot:{snapshot_id}",
            timestamp=timestamp,
        ),
        state=twin.state.model_dump(mode="json"),
        health={name: report.model_dump(mode="json") for name, report in twin.health.items()},
        event_id=event_id,
    )
    new_twin = twin.model_copy(update={"snapshots": [*twin.snapshots, snapshot]})
    return new_twin, snapshot


def snapshot_at(twin: DigitalTwin, sim_time_s: float) -> SnapshotRef | None:
    """Return the latest snapshot at or before ``sim_time_s`` (nearest-past)."""
    candidates = [s for s in twin.snapshots if s.sim_time_s <= sim_time_s + 1e-9]
    if not candidates:
        return None
    return max(candidates, key=lambda s: (s.sim_time_s, s.version))


def reconstruct_at(twin: DigitalTwin, sim_time_s: float) -> dict[str, object]:
    """Reconstruct the twin state at ``sim_time_s`` from snapshot history."""
    snap = snapshot_at(twin, sim_time_s)
    if snap is None:
        raise NotFoundError(f"no snapshot at or before t={sim_time_s}")
    return snap.state


class ReplayResult:
    """The reconstructed twin plus the steps that produced it."""

    def __init__(self, twin: DigitalTwin, steps: list[dict[str, object]]):
        self.twin = twin
        self.steps = steps


def replay(
    initial: SnapshotRef,
    telemetry_batches: list[dict[str, float]],
    *,
    spacecraft_id: str,
    start_sim_time_s: float = 0.0,
) -> ReplayResult:
    """Deterministically replay telemetry batches onto a twin.

    ``initial`` is the starting snapshot (an immutable, versioned twin state).
    Each entry in ``telemetry_batches`` is a mapping of measurement name -> value.
    Reconstruction applies each batch through the *same* state update engine used
    for live telemetry, so replay and live evolution share one code path.
    """
    from app.domain.spacecraft import SpacecraftState

    state = SpacecraftState.model_validate(initial.state)
    twin = DigitalTwin(
        spacecraft_id=spacecraft_id,
        timestamp=initial.timestamp,
        sim_time_s=start_sim_time_s,
        version=initial.version,
        state=state,
        provenance={"__snapshot__": initial.provenance},
    )
    steps: list[dict[str, object]] = []
    for index, batch in enumerate(telemetry_batches):
        fields = updates.telemetry_fields(batch)
        if not fields:
            continue
        sim_time_s = start_sim_time_s + float(index + 1)
        update = updates.update_from(
            update_id=f"replay:{index}",
            spacecraft_id=spacecraft_id,
            kind=UpdateKind.TELEMETRY,
            timestamp=initial.timestamp,
            sim_time_s=sim_time_s,
            provenance=Provenance(
                kind=StateProvenance.OBSERVED,
                source=f"replay:{index}",
                timestamp=initial.timestamp,
            ),
            fields=fields,
        )
        twin = updates.apply_update(twin, update)
        steps.append({"index": index, "sim_time_s": sim_time_s, "fields": dict(fields)})
    return ReplayResult(twin, steps)
