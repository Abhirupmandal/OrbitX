"""The Digital Twin state container (Phase 2 core model).

A :class:`DigitalTwin` is the coherent, machine-readable representation of one
spacecraft. It is *not* merely a database row: it continuously evolves as
telemetry is ingested, the state update engine applies changes, health/faults are
evaluated, and the simulator predicts (without ever mutating the twin).

Provenance is kept per-path so the system can always answer
"where did this value come from?" with a typed :class:`Provenance` record.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import TwinMode
from app.domain.spacecraft import SpacecraftState
from app.domain.twin import (
    ActiveFault,
    Deviation,
    HealthReport,
    Provenance,
    SnapshotRef,
    SubsystemTwinState,
    TelemetryQualityAssessment,
)


class DigitalTwin(BaseModel):
    """Coherent digital-twin state for one spacecraft."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    spacecraft_id: str
    mission_id: str | None = None
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    sim_time_s: float = Field(ge=0, default=0.0)
    version: int = Field(ge=0, default=0)

    # The coherent combination of observed/estimated/predicted/executed state.
    state: SpacecraftState
    mode: TwinMode = TwinMode.NOMINAL

    # Per-path provenance: dotted path -> Provenance (e.g. "power.battery_soc").
    provenance: dict[str, Provenance] = Field(default_factory=dict)

    # Per-subsystem operational state and deterministic health.
    subsystems: dict[str, SubsystemTwinState] = Field(default_factory=dict)
    health: dict[str, HealthReport] = Field(default_factory=dict)

    # Active (unresolved) deterministic faults, and observed deviations.
    faults: list[ActiveFault] = Field(default_factory=list)
    deviations: list[Deviation] = Field(default_factory=list)

    # Latest quality assessment and the telemetry id that produced it.
    last_telemetry_id: str | None = None
    telemetry_quality: TelemetryQualityAssessment | None = None

    # Ordered immutable snapshots (twin history).
    snapshots: list[SnapshotRef] = Field(default_factory=list)

    def clone(self) -> "DigitalTwin":
        """Return a deep copy (used to guarantee simulators never mutate the twin)."""
        return self.model_copy(deep=True)

    def set_provenance(self, path: str, provenance: Provenance) -> None:
        """Record the typed provenance for one dotted path."""
        self.provenance[path] = provenance

    def provenance_for(self, path: str) -> Provenance | None:
        """Return the provenance recorded for ``path`` (or ``None``)."""
        return self.provenance.get(path)

    def add_fault(self, fault: ActiveFault) -> None:
        """Append an active fault if it is not already tracked."""
        if all(existing.fault_id != fault.fault_id for existing in self.faults):
            self.faults.append(fault)

    def add_deviation(self, deviation: Deviation) -> None:
        """Append a detected deviation (deduplicated by id)."""
        if all(existing.deviation_id != deviation.deviation_id for existing in self.deviations):
            self.deviations.append(deviation)

    def add_snapshot(self, snapshot: SnapshotRef) -> None:
        """Append an immutable snapshot (snapshots are ordered and append-only)."""
        self.snapshots.append(snapshot)
        self.snapshots.sort(key=lambda s: (s.sim_time_s, s.version))

    def resolve_fault(self, fault_id: str, *, at_s: float) -> bool:
        """Mark a tracked fault resolved at ``at_s``. Returns False if unknown."""
        for fault in self.faults:
            if fault.fault_id == fault_id and not fault.resolved:
                fault.resolved = True
                fault.resolved_at_s = at_s
                return True
        return False
