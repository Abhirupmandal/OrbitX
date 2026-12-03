"""Digital Twin domain models (Phase 2).

The Digital Twin is a *coherent, continuously evolving, machine-readable
representation* of one spacecraft. It combines five distinct state concepts that
are kept explicitly separate by provenance:

- ``OBSERVED``: direct telemetry measurements (never authority).
- ``ESTIMATED``: best-estimate values derived from measurements/models.
- ``PREDICTED``: simulator output (explicitly synthetic, never authoritative).
- ``EXECUTED``: post-approval authoritative results of executed actions.
- ``TWIN``: the coherent combination maintained by the twin itself.

This file is NOT flight-certified software. It is an engineering/research
simulation representation (AGENTS.md §2, docs/PHASE_2.md §22).
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import (
    DeviationKind,
    StateProvenance,
    SubsystemHealth,
    SubsystemName,
    TelemetryQuality,
    UpdateKind,
)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Provenance(_Base):
    """Typed provenance for a twin value: ``where did this come from?``.

    ``source`` is a short free-form origin (e.g. a telemetry id, a simulation id,
    an action id). The typed ``kind`` field carries the authoritative semantics.
    """

    kind: StateProvenance
    source: str = "initial"
    timestamp: str = Field(description="ISO-8601 UTC timestamp of the origin event.")


class SubsystemTwinState(_Base):
    """Health + operating status of one spacecraft subsystem in the twin."""

    subsystem: SubsystemName
    health: SubsystemHealth = SubsystemHealth.UNKNOWN
    mode: str = "UNKNOWN"
    updated_at_s: float = 0.0
    notes: dict[str, object] = Field(default_factory=dict)


class HealthReport(_Base):
    """Per-subsystem health report computed deterministically from real state."""

    subsystem: SubsystemName
    health: SubsystemHealth = SubsystemHealth.UNKNOWN
    reasons: list[str] = Field(default_factory=list)
    faults: list[str] = Field(default_factory=list)
    computed_at_s: float = 0.0


class ActiveFault(_Base):
    """An active (unresolved) deterministic fault tracked by the twin."""

    fault_id: str
    spacecraft_id: str
    subsystem: SubsystemName
    fault_type: str
    severity: str
    activated_at_s: float
    source: str = "injected"
    metadata: dict[str, object] = Field(default_factory=dict)
    resolved: bool = False
    resolved_at_s: float | None = None


class SnapshotRef(_Base):
    """An immutable, versioned snapshot of the twin state."""

    snapshot_id: str
    spacecraft_id: str
    version: int = Field(ge=0)
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    sim_time_s: float = Field(ge=0)
    provenance: Provenance
    state: dict[str, object]
    health: dict[str, object] = Field(default_factory=dict)
    event_id: str | None = Field(default=None, description="Event reference (SNAPSHOT_CREATED).")


class StateDifference(_Base):
    """A deterministic comparison between two values (expected vs actual)."""

    path: str
    expected: float | None = None
    actual: float | None = None
    delta: float = 0.0
    severity: str = "INFO"
    unit: str = ""


class Deviation(_Base):
    """A detected deterministic deviation from expected behaviour."""

    deviation_id: str
    spacecraft_id: str
    kind: DeviationKind
    severity: str = "INFO"
    observed_at_s: float
    expected: float | None = None
    actual: float | None = None
    message: str = ""
    metadata: dict[str, object] = Field(default_factory=dict)


class TelemetryQualityAssessment(_Base):
    """Quality verdict for one telemetry sample (never silently discarded).

    Every measurement receives an explicit verdict:
    ``VALID``, ``MISSING``, ``STALE``, ``OUT_OF_RANGE``, or ``INVALID``.
    """

    telemetry_id: str
    spacecraft_id: str
    verdict: TelemetryQuality = TelemetryQuality.VALID
    problems: list[str] = Field(default_factory=list)
    assessed_at_s: float = 0.0


class TwinStateUpdate(_Base):
    """A validated update applied to the digital twin by the state update engine."""

    update_id: str
    spacecraft_id: str
    kind: UpdateKind
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    sim_time_s: float = Field(ge=0)
    provenance: Provenance
    fields: dict[str, object] = Field(default_factory=dict)
    source_id: str | None = None
