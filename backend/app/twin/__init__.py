"""Digital Twin subsystem (Phase 2).

Exposes the coherent spacecraft digital twin: telemetry ingestion, the state
update engine, health/fault models, operational-mode transitions, immutable
snapshots, deterministic replay, the difference/deviation engine, and the
simulator projection bridge.
"""
from app.domain.digital_twin import DigitalTwin
from app.domain.twin import (
    ActiveFault,
    Deviation,
    HealthReport,
    Provenance,
    SnapshotRef,
    StateDifference,
    SubsystemTwinState,
    TelemetryQualityAssessment,
    TwinStateUpdate,
)

__all__ = [
    "ActiveFault",
    "Deviation",
    "DigitalTwin",
    "HealthReport",
    "Provenance",
    "SnapshotRef",
    "StateDifference",
    "SubsystemTwinState",
    "TelemetryQualityAssessment",
    "TwinStateUpdate",
]
