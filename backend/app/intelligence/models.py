"""Typed intelligence contracts (Phase 3 §5, §10, §12–§14, §17, §22–§23).

These Pydantic models are the machine-readable interface of the telemetry
intelligence layer. They deliberately use evidence terminology (``anomaly``,
``deviation``, ``evidence``, ``correlated``) rather than diagnosis terminology:
Phase 3 establishes *what is unusual*, not *what caused it*.

Every model is ``extra="forbid"`` so an upstream change can never silently smuggle
new fields into the wire contract.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import (
    AnomalyClass,
    CorrelationKind,
    DetectorKind,
    EvidenceStrength,
    IncidentStatus,
    Priority,
    Severity,
    StateProvenance,
    SubsystemName,
    TelemetryQuality,
)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# --- §5 Signal model --------------------------------------------------------
class Signal(_Base):
    """A canonical telemetry signal (one metric sample).

    The intelligence layer must be able to trace a signal back to its source
    telemetry, so ``telemetry_id`` (and ``source``) preserve original identity.
    """

    signal_id: str
    spacecraft_id: str
    subsystem: SubsystemName
    metric: str
    value: float
    unit: str = ""
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    quality: TelemetryQuality = TelemetryQuality.VALID
    provenance: StateProvenance = StateProvenance.OBSERVED
    source: str = "telemetry"
    telemetry_id: str | None = None
    sequence: int = Field(ge=0, default=0)
    #: Deterministic simulation-time anchor; wall-clock is never used here.
    observed_at_s: float = Field(ge=0.0, default=0.0)


# --- §10 Anomaly result -----------------------------------------------------
class AnomalySignal(_Base):
    """A deterministic anomaly: behaviour that differs from expected behaviour.

    This is explicitly *not* a diagnosis. ``expected`` / ``deviation`` /
    ``deviation_sigma`` describe the evidence; ``explanation`` is a short,
    deterministic, human-readable justification.
    """

    anomaly_id: str
    spacecraft_id: str
    subsystem: SubsystemName
    metric: str
    detector: DetectorKind
    anomaly_class: AnomalyClass = AnomalyClass.PHYSICAL_ANOMALY
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    observed_at_s: float = Field(ge=0.0, default=0.0)
    observed: float | None = None
    expected: float | None = None
    deviation: float | None = None
    deviation_sigma: float | None = None
    severity: Severity = Severity.LOW
    evidence: EvidenceStrength = EvidenceStrength.WEAK
    sample_count: int = Field(ge=1, default=1)
    detector_count: int = Field(ge=1, default=1)
    persistence_count: int = Field(ge=1, default=1)
    persistence_duration_s: float = Field(ge=0.0, default=0.0)
    source_telemetry_ids: list[str] = Field(default_factory=list)
    explanation: str = ""
    metadata: dict[str, object] = Field(default_factory=dict)


# --- §12–13 Correlation -----------------------------------------------------
class Correlation(_Base):
    """A deterministic association between two or more anomalies.

    Correlation is *association*, never causation. ``rationale`` states the exact
    temporal/structural rule that produced the association.
    """

    correlation_id: str
    spacecraft_id: str
    kind: CorrelationKind
    anomaly_ids: list[str]
    subsystems: list[SubsystemName]
    metrics: list[str]
    time_span_s: float = Field(ge=0.0, default=0.0)
    severity: Severity = Severity.LOW
    window_s: float = Field(ge=0.0, default=0.0)
    rationale: str = ""


# --- §17 Operational prioritization -----------------------------------------
class AlertPriority(_Base):
    """Deterministic operational priority with an explicit score breakdown.

    ``components`` records every additive contribution so the system can always
    explain *why this event received this priority*.
    """

    level: Priority = Priority.LOW
    score: float = Field(ge=0.0, le=1.0, default=0.0)
    components: dict[str, float] = Field(default_factory=dict)
    rationale: str = ""


# --- §14 Incident -----------------------------------------------------------
class Incident(_Base):
    """A group of related anomalies/signals (an intelligence, not a diagnosis).

    ``RESOLVED`` refers to the *intelligence* incident only and is reached on
    deterministic evidence or explicit external input — never autonomously
    "fixing" a spacecraft fault (Phase 3 §14).
    """

    incident_id: str
    spacecraft_id: str
    status: IncidentStatus = IncidentStatus.OPEN
    severity: Severity = Severity.LOW
    correlation_key: str = ""
    primary_subsystem: SubsystemName
    primary_metric: str
    anomaly_class: AnomalyClass = AnomalyClass.PHYSICAL_ANOMALY
    start_time: str = Field(description="ISO-8601 UTC timestamp.")
    last_update: str = Field(description="ISO-8601 UTC timestamp.")
    start_s: float = Field(ge=0.0, default=0.0)
    last_update_s: float = Field(ge=0.0, default=0.0)
    affected_subsystems: list[SubsystemName] = Field(default_factory=list)
    anomaly_ids: list[str] = Field(default_factory=list)
    correlation_ids: list[str] = Field(default_factory=list)
    evidence: EvidenceStrength = EvidenceStrength.WEAK
    priority: AlertPriority = Field(default_factory=AlertPriority)
    update_count: int = Field(ge=1, default=1)
    escalation_reasons: list[str] = Field(default_factory=list)
    resolution_reason: str | None = None


# --- §22 Detection metrics --------------------------------------------------
class DetectionMetrics(_Base):
    """Deterministic ground-truth evaluation metrics.

    Only meaningful when a ground truth is available (benchmark/evaluation mode).
    Live operational detection reports counts without claiming TNs.
    """

    true_positives: int = Field(ge=0, default=0)
    false_positives: int = Field(ge=0, default=0)
    true_negatives: int = Field(ge=0, default=0)
    false_negatives: int = Field(ge=0, default=0)
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0
    false_alarm_rate: float = 0.0
    missed_detection_rate: float = 0.0
    detection_latency_s: float | None = None


# --- §23/§24 Run + benchmark records ---------------------------------------
class IntelligenceRun(_Base):
    """Machine-readable outcome of one intelligence run over a telemetry stream."""

    run_id: str
    spacecraft_id: str
    scenario: str = ""
    seed: int | None = None
    record_count: int = Field(ge=0, default=0)
    signal_count: int = Field(ge=0, default=0)
    anomaly_count: int = Field(ge=0, default=0)
    correlation_count: int = Field(ge=0, default=0)
    incident_count: int = Field(ge=0, default=0)
    data_quality_anomaly_count: int = Field(ge=0, default=0)
    ground_truth_faults: list[str] = Field(default_factory=list)
    metrics: DetectionMetrics = Field(default_factory=DetectionMetrics)
    synthetic: bool = True
    timestamp: str = Field(description="ISO-8601 UTC timestamp.")
    deterministic: bool = True
    #: Wall-clock execution metadata — kept strictly separate from the
    #: deterministic result (Phase 3 §23, §35).
    duration_s: float | None = None


class BenchmarkRecord(_Base):
    """A reproducible research benchmark record (Phase 3 §23).

    The deterministic result (inputs, configuration, detections, metrics) is kept
    separate from the wall-clock ``execution`` metadata so a benchmark can be
    reproduced byte-for-byte on any machine.
    """

    experiment_id: str
    scenario: str
    seed: int | None = None
    spacecraft_id: str = "SC-1"
    initial_state: dict[str, object] = Field(default_factory=dict)
    record_count: int = Field(ge=0, default=0)
    injected_faults: list[str] = Field(default_factory=list)
    detected_anomalies: list[str] = Field(default_factory=list)
    incidents: list[str] = Field(default_factory=list)
    ground_truth: list[str] = Field(default_factory=list)
    metrics: DetectionMetrics = Field(default_factory=DetectionMetrics)
    detector_config: dict[str, object] = Field(default_factory=dict)
    config: dict[str, object] = Field(default_factory=dict)
    execution: dict[str, object] = Field(default_factory=dict)
    synthetic: bool = True


__all__ = [
    "AlertPriority",
    "AnomalySignal",
    "BenchmarkRecord",
    "Correlation",
    "DetectionMetrics",
    "Incident",
    "IntelligenceRun",
    "Signal",
]
