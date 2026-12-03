"""Integration boundaries: health, fault injection, provenance (Phase 3 §19–§21).

These functions *read* Phase 2 twin artefacts and translate them into
intelligence-neutral descriptions. They never mutate the twin, never touch the
Execution Gate, and never let an anomaly be confused with a fault diagnosis.

Boundary rules enforced here:

- A **fault** is an authoritative Phase 2 state (injected or detected by the twin
  health model). An **anomaly** is what the Phase 3 pipeline observed. The two are
  kept in separate namespaces so "detected anomaly" can never masquerade as "known
  root cause" (§21).
- Fault *injection* ground truth is data supplied by a deterministic scenario; it
  is recorded as ground truth, never asserted as a detection (§20).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.digital_twin import DigitalTwin
from app.domain.enums import SubsystemName
from app.intelligence.evaluation import FaultWindow, GroundTruth


@dataclass(frozen=True)
class HealthSnapshot:
    """A read-only projection of twin health for intelligence correlation."""

    spacecraft_id: str
    overall: str
    subsystems: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {"spacecraft_id": self.spacecraft_id, "overall": self.overall, "subsystems": dict(self.subsystems)}


def snapshot_health(twin: DigitalTwin) -> HealthSnapshot:
    """Project the twin's subsystem health without modifying it (§19)."""
    subsystems: dict[str, str] = {}
    for name, report in sorted(twin.health.items()):
        status = getattr(report, "status", None)
        subsystems[name] = status.value if hasattr(status, "value") else str(status)
    overall = getattr(twin, "overall_health", None)
    overall_value = overall.value if hasattr(overall, "value") else str(overall) if overall is not None else "UNKNOWN"
    return HealthSnapshot(spacecraft_id=twin.spacecraft_id, overall=overall_value, subsystems=subsystems)


def active_fault_types(twin: DigitalTwin) -> list[str]:
    """Return the authoritative fault types currently active on the twin (§21).

    This is ground-truth-adjacent information from Phase 2. It is returned for
    *evaluation only*; it is never merged into detected anomalies.
    """
    types: list[str] = []
    for fault in twin.active_faults:
        fault_type = getattr(fault, "fault_type", None)
        value = fault_type.value if hasattr(fault_type, "value") else str(fault_type)
        if value not in types:
            types.append(value)
    return types


def ground_truth_from_windows(windows: list[tuple[str, str, float, float]]) -> GroundTruth:
    """Build explicit ground truth from ``(subsystem, fault_type, start_s, end_s)``.

    Fault *injection* is therefore always represented as an explicit, separate
    input — never inferred from detections (§20).
    """
    faults: list[FaultWindow] = []
    for subsystem, fault_type, start_s, end_s in windows:
        faults.append(FaultWindow(SubsystemName(subsystem), fault_type, start_s, end_s))
    return GroundTruth(faults=faults, nominals=[])


__all__ = ["HealthSnapshot", "active_fault_types", "ground_truth_from_windows", "snapshot_health"]
