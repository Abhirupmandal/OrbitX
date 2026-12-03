"""Comprehensive tests for the Phase 3 telemetry-intelligence layer (§29).

This suite pins the *unit-level deterministic behaviour* of every stage of the
pipeline documented in the Phase 3 §37 engineering order:

    signal contract (§5) -> feature extraction (§6) -> temporal windows (§7)
    -> baselines (§8) -> detectors (§9) -> anomaly model + evidence (§10-11)
    -> correlation (§12-13) -> incident formation/dedup/escalation (§14-16)
    -> prioritization (§17) -> data-quality + integration boundaries (§18-19)
    -> evaluation metrics (§20-22) -> benchmark record (§23) -> replay (§24)
    -> events (§25) -> persistence (§26) -> API (§27)

The tests assert *verified reality*: each expectation mirrors an explicit,
documented rule in the implementation. They are read-only with respect to
spacecraft state — the intelligence layer has no execution authority
(AGENTS.md §2, Phase 3 §3/§33).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.dependencies import get_application, get_db, get_twin_service
from app.api.main import create_app
from app.domain.enums import (
    AnomalyClass,
    CorrelationKind,
    DetectorKind,
    EvidenceStrength,
    IncidentStatus,
    Priority,
    Severity,
    SubsystemName,
    TelemetryQuality,
)
from app.domain.telemetry import TelemetryRecord
from app.intelligence import scenarios
from app.intelligence.anomaly import detectors
from app.intelligence.anomaly.engine import AnomalyEngine, derive_evidence
from app.intelligence.benchmark import build_benchmark_record
from app.intelligence.correlation.engine import CorrelationConfig, CorrelationEngine
from app.intelligence.evaluation import FaultWindow, GroundTruth, NominalWindow, evaluate
from app.intelligence.incidents.engine import IncidentFormer, correlation_key
from app.intelligence.integration import active_fault_types, ground_truth_from_windows, snapshot_health
from app.intelligence.models import (
    AlertPriority,
    AnomalySignal,
    BenchmarkRecord,
    Correlation,
    Incident,
    IntelligenceRun,
    Signal,
)
from app.intelligence.prioritization.engine import WEIGHTS, PriorityEngine
from app.intelligence.replay import is_reproducible, replay, replay_signature
from app.intelligence.repository import IntelligenceRepository
from app.intelligence.service import IntelligenceConfig, IntelligenceService
from app.intelligence.signalizer import signalize_record
from app.intelligence.signals import features, schema
from app.intelligence.signals.baseline import BaselineValue, RollingBaseline, StaticBaseline, deviation
from app.intelligence.signals.window import FixedWindow, RollingWindow, WindowBuffer
from app.platform.events import EventBus
from app.platform.ids import new_ulid

TS = "2026-09-18T00:00:00Z"
SPACECRAFT = "SC-T"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _record(measurements: dict[str, float], *, sequence: int = 0) -> TelemetryRecord:
    return TelemetryRecord(
        telemetry_id=new_ulid(),
        spacecraft_id=SPACECRAFT,
        sequence=sequence,
        timestamp=TS,
        measurements=measurements,
    )


def _signal(
    metric: str,
    value: float,
    *,
    quality: TelemetryQuality = TelemetryQuality.VALID,
    at_s: float = 0.0,
) -> Signal:
    spec = schema.spec_for(metric)
    return Signal(
        signal_id=new_ulid(),
        spacecraft_id=SPACECRAFT,
        subsystem=spec.subsystem if spec else SubsystemName.PAYLOAD,
        metric=metric,
        value=value,
        unit=spec.unit if spec else "",
        timestamp=TS,
        quality=quality,
        telemetry_id=new_ulid(),
        observed_at_s=at_s,
    )


def _anomaly(
    metric: str,
    *,
    subsystem: SubsystemName | None = None,
    at_s: float = 0.0,
    severity: Severity = Severity.MEDIUM,
    deviation: float | None = 1.0,
    evidence: EvidenceStrength = EvidenceStrength.WEAK,
    anomaly_class: AnomalyClass = AnomalyClass.PHYSICAL_ANOMALY,
    detector: DetectorKind = DetectorKind.THRESHOLD,
    anomaly_id: str | None = None,
    sample_count: int = 1,
    persistence_count: int = 1,
) -> AnomalySignal:
    spec = schema.spec_for(metric)
    resolved = subsystem or (spec.subsystem if spec else SubsystemName.PAYLOAD)
    return AnomalySignal(
        anomaly_id=anomaly_id or new_ulid(),
        spacecraft_id=SPACECRAFT,
        subsystem=resolved,
        metric=metric,
        detector=detector,
        anomaly_class=anomaly_class,
        timestamp=TS,
        observed_at_s=at_s,
        severity=severity,
        evidence=evidence,
        sample_count=sample_count,
        persistence_count=persistence_count,
        deviation=deviation,
    )


def _ctx(
    metric: str,
    value: float,
    *,
    baseline: object | None = None,
    window_values: list[float] | None = None,
    window_times: list[float] | None = None,
    rate: float | None = None,
    count: int = 1,
) -> detectors.DetectorContext:
    values = list(window_values) if window_values is not None else [value]
    fs = features.FeatureSet(count=count, current=value, rate=rate, samples=values)
    return detectors.DetectorContext(
        signal=_signal(metric, value),
        features=fs,
        window_values=values,
        window_times=list(window_times or []),
        baseline=baseline,
    )


def _former() -> IncidentFormer:
    counter = {"n": 0}

    def nid() -> str:
        counter["n"] += 1
        return f"INC-{counter['n']:03d}"

    return IncidentFormer(new_id=nid)


def _incident(
    incident_id: str,
    *,
    status: IncidentStatus = IncidentStatus.OPEN,
    priority: AlertPriority | None = None,
) -> Incident:
    return Incident(
        incident_id=incident_id,
        spacecraft_id=SPACECRAFT,
        status=status,
        severity=Severity.HIGH,
        correlation_key="POWER:battery_soc",
        primary_subsystem=SubsystemName.POWER,
        primary_metric="battery_soc",
        start_time=TS,
        last_update=TS,
        priority=priority or AlertPriority(),
    )


def _stream() -> list[tuple[TelemetryRecord, float, TelemetryQuality]]:
    rows = [
        (_record({"battery_soc": 0.90, "generation_w": 120.0}, sequence=i), float(i), TelemetryQuality.VALID)
        for i in range(3)
    ]
    rows.append((_record({"battery_soc": 0.10, "generation_w": 120.0}, sequence=3), 3.0, TelemetryQuality.VALID))
    return rows


# --------------------------------------------------------------------------- #
# §5 Signal contract + signalizer
# --------------------------------------------------------------------------- #
def test_signalizer_maps_metrics_in_sorted_order() -> None:
    record = _record({"generation_w": 120.0, "battery_soc": 0.9})
    signals = signalize_record(record, observed_at_s=0.0)
    assert [s.metric for s in signals] == ["battery_soc", "generation_w"]
    assert all(s.telemetry_id == record.telemetry_id for s in signals)
    assert all(s.sequence == record.sequence for s in signals)
    battery = signals[0]
    assert battery.subsystem is SubsystemName.POWER
    assert battery.unit == "-"
    assert battery.provenance.value == "OBSERVED"


def test_signalizer_preserves_unknown_metric_without_dropping() -> None:
    signals = signalize_record(_record({"mystery_metric": 1.0}), observed_at_s=0.0)
    assert len(signals) == 1
    assert signals[0].metric == "mystery_metric"
    assert signals[0].subsystem is SubsystemName.PAYLOAD
    assert signals[0].unit == ""


def test_signalizer_forces_non_finite_to_invalid() -> None:
    signals = signalize_record(_record({"battery_soc": float("nan")}), observed_at_s=0.0)
    assert signals[0].quality is TelemetryQuality.INVALID


def test_signal_model_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Signal(
            signal_id="s",
            spacecraft_id=SPACECRAFT,
            subsystem=SubsystemName.POWER,
            metric="battery_soc",
            value=1.0,
            timestamp=TS,
            unexpected=1,
        )


# --------------------------------------------------------------------------- #
# §6 Feature extraction
# --------------------------------------------------------------------------- #
def test_feature_scalar_functions() -> None:
    assert features.mean([]) is None
    assert features.mean([1.0, 2.0, 3.0]) == 2.0
    assert features.median([1.0, 2.0, 3.0]) == 2.0
    assert features.median([1.0, 2.0, 3.0, 4.0]) == 2.5
    assert features.variance([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]) == 4.0
    assert features.stdev([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]) == 2.0
    assert features.value_range([1.0, 5.0]) == 4.0
    assert features.delta([1.0, 2.0, 3.0]) == 2.0
    assert features.delta([5.0]) == 0.0


def test_feature_rate_and_slope() -> None:
    assert features.rate([0.0, 10.0], [0.0, 2.0]) == 5.0
    assert features.rate([1.0], [0.0]) is None
    assert features.rate([1.0, 2.0], [3.0, 3.0]) is None
    assert features.slope([0.0, 2.0, 4.0], [0.0, 1.0, 2.0]) == 2.0
    assert features.slope([1.0], [0.0]) is None


def test_feature_ema_and_rolling() -> None:
    assert features.ema([1.0, 2.0, 3.0], alpha=0.5) == 2.25
    with pytest.raises(ValueError):
        features.ema([1.0], alpha=0.0)
    assert features.rolling_mean([1.0, 2.0, 3.0, 4.0], 2) == 3.5
    assert features.rolling_mean([1.0], 2) is None
    assert features.rolling_stdev([1.0, 2.0, 3.0, 4.0], 2) == 0.5
    with pytest.raises(ValueError):
        features.rolling_mean([1.0], 0)


def test_persistence_duration() -> None:
    assert features.persistence_duration([1.0, 5.0]) == 4.0
    assert features.persistence_duration([1.0]) == 0.0


def test_extract_bundles_features_and_baseline_deviation() -> None:
    fs = features.extract([0.9, 0.9, 0.9], [0.0, 1.0, 2.0], rolling_window=2, baseline=0.9)
    assert fs.count == 3
    assert fs.current == 0.9
    assert fs.samples == [0.9, 0.9, 0.9]
    assert fs.baseline_deviation == 0.0
    assert fs.rolling_mean == 0.9
    assert "samples" not in fs.as_dict()


# --------------------------------------------------------------------------- #
# §7 Temporal windows
# --------------------------------------------------------------------------- #
def test_fixed_window_slices_recent_samples() -> None:
    buf = WindowBuffer(window=FixedWindow(3))
    for i in range(5):
        buf.push(float(i), float(i))
    assert buf.samples() == [2.0, 3.0, 4.0]
    assert FixedWindow(3).describe() == {"kind": "fixed", "size": 3}
    with pytest.raises(ValueError):
        FixedWindow(0)


def test_rolling_window_is_time_based_and_capped() -> None:
    buf = WindowBuffer(window=RollingWindow(span_s=1.5, max_samples=10))
    for t in (0.0, 1.0, 2.0):
        buf.push(t, t)
    assert buf.samples() == [1.0, 2.0]

    capped = WindowBuffer(window=RollingWindow(span_s=100.0, max_samples=2))
    for i in range(3):
        capped.push(float(i), float(i))
    assert capped.samples() == [1.0, 2.0]

    with pytest.raises(ValueError):
        RollingWindow(span_s=0.0)


# --------------------------------------------------------------------------- #
# §8 Baselines
# --------------------------------------------------------------------------- #
def test_static_baseline_lookup() -> None:
    sb = StaticBaseline()
    assert sb.available("battery_soc") is True
    assert sb.expected("battery_soc") == 0.90
    assert sb.sigma("battery_soc") == 0.05
    assert sb.available("nope") is False
    assert sb.expected("nope") is None
    assert list(sb.as_dict())[0] == "battery_energy_wh"


def test_rolling_baseline_gating_and_stats() -> None:
    rb = RollingBaseline(history=3, min_samples=2)
    rb.observe("battery_soc", 0.9)
    assert rb.available("battery_soc") is False
    assert rb.expected("battery_soc") is None
    rb.observe("battery_soc", 0.8)
    assert rb.available("battery_soc") is True
    assert rb.expected("battery_soc") == 0.85
    assert rb.sigma("battery_soc") == 0.05
    rb.observe_many({"battery_soc": 0.7, "generation_w": 120.0})
    rb.observe("battery_soc", 0.6)
    assert rb.count("battery_soc") == 3


def test_rolling_baseline_preserves_zero_variance() -> None:
    rb = RollingBaseline(min_samples=2)
    rb.observe("battery_soc", 0.9)
    rb.observe("battery_soc", 0.9)
    assert rb.sigma("battery_soc") == 0.0


def test_baseline_value_requires_positive_sigma() -> None:
    with pytest.raises(ValueError):
        BaselineValue(1.0, 0.0)


def test_deviation_signed_sigma() -> None:
    assert deviation(1.0, 0.0, 0.5) == (1.0, 2.0)
    assert deviation(1.0, 0.0, 0.0) == (1.0, None)


# --------------------------------------------------------------------------- #
# §9 Detectors
# --------------------------------------------------------------------------- #
def test_threshold_detector_direction_aware_below() -> None:
    critical = detectors.detect_threshold(_ctx("battery_soc", 0.10))
    assert critical.fired is True
    assert critical.severity is Severity.CRITICAL
    assert critical.expected == 0.15
    warning = detectors.detect_threshold(_ctx("battery_soc", 0.25))
    assert warning.fired is True
    assert warning.severity is Severity.MEDIUM
    nominal = detectors.detect_threshold(_ctx("battery_soc", 0.50))
    assert nominal.fired is False


def test_threshold_detector_direction_aware_above() -> None:
    assert detectors.detect_threshold(_ctx("thermal_temperature_k", 335.0)).severity is Severity.CRITICAL
    assert detectors.detect_threshold(_ctx("thermal_temperature_k", 325.0)).severity is Severity.MEDIUM
    assert detectors.detect_threshold(_ctx("thermal_temperature_k", 300.0)).fired is False


def test_threshold_detector_abstains_without_a_documented_bound() -> None:
    result = detectors.detect_threshold(_ctx("orbit_phase_rad", 0.5))
    assert result.fired is False
    assert "no threshold" in result.explanation


def test_zscore_detector_fires_from_baseline() -> None:
    fired = detectors.detect_zscore(_ctx("battery_soc", 0.10, baseline=StaticBaseline()))
    assert fired.fired is True
    assert fired.severity is Severity.CRITICAL
    assert fired.deviation_sigma is not None and fired.deviation_sigma < 0
    nominal = detectors.detect_zscore(_ctx("battery_soc", 0.92, baseline=StaticBaseline()))
    assert nominal.fired is False


def test_zscore_detector_abstains_on_zero_variance_baseline() -> None:
    rb = RollingBaseline(min_samples=2)
    rb.observe("battery_soc", 0.9)
    rb.observe("battery_soc", 0.9)
    result = detectors.detect_zscore(_ctx("battery_soc", 0.9, baseline=rb))
    assert result.fired is False
    assert "zero-variance" in result.explanation


def test_rate_of_change_detector_uses_engineering_envelope() -> None:
    fired = detectors.detect_rate_of_change(_ctx("generation_w", 120.0, rate=200.0))
    assert fired.fired is True
    assert fired.severity is Severity.HIGH
    assert detectors.detect_rate_of_change(_ctx("generation_w", 120.0, rate=50.0)).fired is False
    assert detectors.detect_rate_of_change(_ctx("generation_w", 120.0, rate=None)).fired is False


def test_persistence_detector_requires_a_sustained_condition() -> None:
    fired = detectors.detect_persistence(
        _ctx(
            "battery_soc",
            0.5,
            baseline=StaticBaseline(),
            window_values=[0.5, 0.5, 0.5],
            window_times=[0.0, 1.0, 2.0],
        )
    )
    assert fired.fired is True
    assert fired.severity is Severity.CRITICAL
    insufficient = detectors.detect_persistence(
        _ctx("battery_soc", 0.5, baseline=StaticBaseline(), window_values=[0.5])
    )
    assert insufficient.fired is False
    one_within_band = detectors.detect_persistence(
        _ctx("battery_soc", 0.5, baseline=StaticBaseline(), window_values=[0.5, 0.5, 0.9])
    )
    assert one_within_band.fired is False


@pytest.mark.parametrize(
    ("sigma", "expected"),
    [
        (None, Severity.LOW),
        (2.9, Severity.LOW),
        (3.0, Severity.MEDIUM),
        (4.5, Severity.HIGH),
        (6.0, Severity.CRITICAL),
        (-7.0, Severity.CRITICAL),
    ],
)
def test_severity_from_sigma_bands(sigma: float | None, expected: Severity) -> None:
    assert detectors.severity_from_sigma(sigma) is expected


# --------------------------------------------------------------------------- #
# §10-11 Anomaly engine + evidence derivation
# --------------------------------------------------------------------------- #
def test_anomaly_engine_fuses_detectors_to_max_severity() -> None:
    engine = AnomalyEngine()
    anomaly = engine.evaluate(
        _signal("battery_soc", 0.10),
        features.extract([0.10], [0.0]),
        baseline=StaticBaseline(),
    )
    assert anomaly is not None
    assert anomaly.anomaly_class is AnomalyClass.PHYSICAL_ANOMALY
    assert anomaly.severity is Severity.CRITICAL
    # Ties are broken by the fixed detector priority (THRESHOLD wins over ZSCORE).
    assert anomaly.detector is DetectorKind.THRESHOLD


def test_anomaly_engine_returns_none_when_nominal() -> None:
    engine = AnomalyEngine()
    anomaly = engine.evaluate(
        _signal("generation_w", 120.0),
        features.extract([120.0], [0.0]),
        baseline=StaticBaseline(),
    )
    assert anomaly is None


def test_anomaly_engine_isolates_zscore_detector() -> None:
    engine = AnomalyEngine()
    anomaly = engine.evaluate(
        _signal("orbit_phase_rad", 1.7),
        features.extract([1.7], [0.0]),
        baseline=StaticBaseline(),
    )
    assert anomaly is not None
    assert anomaly.detector is DetectorKind.ZSCORE
    assert anomaly.severity is Severity.HIGH
    assert anomaly.evidence is EvidenceStrength.MODERATE


@pytest.mark.parametrize(
    ("quality", "severity"),
    [
        (TelemetryQuality.INVALID, Severity.HIGH),
        (TelemetryQuality.OUT_OF_RANGE, Severity.HIGH),
        (TelemetryQuality.STALE, Severity.MEDIUM),
        (TelemetryQuality.MISSING, Severity.MEDIUM),
    ],
)
def test_anomaly_engine_classifies_data_quality(quality: TelemetryQuality, severity: Severity) -> None:
    engine = AnomalyEngine()
    anomaly = engine.evaluate(_signal("battery_soc", 0.1, quality=quality), features.FeatureSet(count=1))
    assert anomaly is not None
    assert anomaly.anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY
    assert anomaly.severity is severity
    assert anomaly.expected is None


def test_data_quality_evidence_strengthens_with_corroboration() -> None:
    engine = AnomalyEngine()
    anomaly = engine.evaluate(
        _signal("battery_soc", 0.1, quality=TelemetryQuality.INVALID),
        features.FeatureSet(count=1),
        subsystem_corroboration=1,
    )
    assert anomaly is not None
    assert anomaly.evidence is EvidenceStrength.MODERATE


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"detector_count": 2, "sample_count": 1, "persistence_count": 1}, EvidenceStrength.STRONG),
        ({"detector_count": 1, "sample_count": 3, "persistence_count": 1}, EvidenceStrength.MODERATE),
        (
            {"detector_count": 1, "sample_count": 1, "persistence_count": 1, "deviation_sigma": 3.5},
            EvidenceStrength.MODERATE,
        ),
        (
            {"detector_count": 1, "sample_count": 1, "persistence_count": 1, "subsystem_corroboration": 1},
            EvidenceStrength.MODERATE,
        ),
        ({"detector_count": 1, "sample_count": 5, "persistence_count": 3}, EvidenceStrength.STRONG),
        ({"detector_count": 1, "sample_count": 1, "persistence_count": 1}, EvidenceStrength.WEAK),
    ],
)
def test_derive_evidence_rules(kwargs: dict[str, int], expected: EvidenceStrength) -> None:
    assert derive_evidence(**kwargs) is expected


# --------------------------------------------------------------------------- #
# §12-13 Correlation
# --------------------------------------------------------------------------- #
def test_correlation_config_defaults() -> None:
    cfg = CorrelationConfig()
    assert cfg.window_s == 30.0
    assert cfg.min_members == 2


def test_correlation_simultaneous_distinct_metrics() -> None:
    anomalies = [
        _anomaly("battery_soc", at_s=0.0, anomaly_id="A1"),
        _anomaly("generation_w", at_s=0.0, anomaly_id="A2"),
    ]
    correlations = CorrelationEngine().correlate(anomalies)
    assert len(correlations) == 1
    assert correlations[0].kind is CorrelationKind.SIMULTANEOUS
    assert set(correlations[0].metrics) == {"battery_soc", "generation_w"}


def test_correlation_near_simultaneous_and_followed_by() -> None:
    near = CorrelationEngine().correlate(
        [_anomaly("battery_soc", at_s=0.0, anomaly_id="A1"), _anomaly("generation_w", at_s=3.0, anomaly_id="A2")]
    )
    assert near[0].kind is CorrelationKind.NEAR_SIMULTANEOUS
    followed = CorrelationEngine().correlate(
        [_anomaly("battery_soc", at_s=0.0, anomaly_id="A1"), _anomaly("generation_w", at_s=20.0, anomaly_id="A2")]
    )
    assert followed[0].kind is CorrelationKind.FOLLOWED_BY


def test_correlation_repeated_vs_escalating() -> None:
    repeated = CorrelationEngine().correlate(
        [
            _anomaly("battery_soc", at_s=0.0, deviation=1.0, anomaly_id="A1"),
            _anomaly("battery_soc", at_s=1.0, deviation=1.0, anomaly_id="A2"),
        ]
    )
    assert repeated[0].kind is CorrelationKind.REPEATED
    escalating = CorrelationEngine().correlate(
        [
            _anomaly("battery_soc", at_s=0.0, deviation=1.0, anomaly_id="A1"),
            _anomaly("battery_soc", at_s=1.0, deviation=3.0, anomaly_id="A2"),
        ]
    )
    assert escalating[0].kind is CorrelationKind.ESCALATING


def test_correlation_respects_window_and_min_members() -> None:
    assert CorrelationEngine().correlate([_anomaly("battery_soc", at_s=0.0, anomaly_id="A1")]) == []
    split = CorrelationEngine().correlate(
        [_anomaly("battery_soc", at_s=0.0, anomaly_id="A1"), _anomaly("generation_w", at_s=40.0, anomaly_id="A2")]
    )
    assert split == []


# --------------------------------------------------------------------------- #
# §14-16 Incidents: formation, dedup, escalation, resolve
# --------------------------------------------------------------------------- #
def test_correlation_key_format() -> None:
    assert correlation_key(SubsystemName.POWER, "battery_soc") == "POWER:battery_soc"


def test_incident_former_opens_incident() -> None:
    former = _former()
    update = former.form([_anomaly("battery_soc", at_s=0.0, anomaly_id="A1")], timestamp=TS, now_s=0.0)
    assert len(update.opened) == 1
    incident = update.opened[0]
    assert incident.status is IncidentStatus.OPEN
    assert incident.correlation_key == "POWER:battery_soc"
    assert len(former.open_incidents) == 1


def test_incident_deduplicates_by_correlation_key() -> None:
    former = _former()
    former.form([_anomaly("battery_soc", at_s=0.0, anomaly_id="A1")], timestamp=TS, now_s=0.0)
    update = former.form([_anomaly("battery_soc", at_s=1.0, anomaly_id="A2")], timestamp=TS, now_s=1.0)
    assert len(update.updated) == 1
    assert len(update.opened) == 0
    incident = update.updated[0]
    assert incident.anomaly_ids == ["A1", "A2"]
    assert incident.update_count == 2


def test_incident_escalates_and_switches_to_investigating() -> None:
    former = _former()
    former.form(
        [_anomaly("battery_soc", at_s=0.0, severity=Severity.MEDIUM, evidence=EvidenceStrength.WEAK, anomaly_id="A1")],
        timestamp=TS,
        now_s=0.0,
    )
    update = former.form(
        [_anomaly("battery_soc", at_s=1.0, severity=Severity.HIGH, evidence=EvidenceStrength.STRONG, anomaly_id="A2")],
        timestamp=TS,
        now_s=1.0,
    )
    assert len(update.escalated) == 1
    incident = update.escalated[0]
    assert incident.status is IncidentStatus.INVESTIGATING
    assert any("severity increased" in reason for reason in incident.escalation_reasons)
    assert any("evidence strengthened" in reason for reason in incident.escalation_reasons)


def test_incident_auto_resolves_only_the_intelligence_object() -> None:
    former = _former()
    former.form([_anomaly("battery_soc", at_s=0.0, anomaly_id="A1")], timestamp=TS, now_s=0.0)
    update = former.form([], timestamp=TS, now_s=200.0)
    assert len(update.resolved) == 1
    assert update.resolved[0].status is IncidentStatus.RESOLVED
    assert update.resolved[0].resolution_reason is not None
    assert former.open_incidents == []


def test_incident_explicit_resolve_and_set_status() -> None:
    former = _former()
    incident_id = former.form([_anomaly("battery_soc", at_s=0.0, anomaly_id="A1")], timestamp=TS, now_s=0.0).opened[
        0
    ].incident_id
    contained = former.set_status(incident_id, IncidentStatus.CONTAINED, timestamp=TS, now_s=1.0)
    assert contained is not None and contained.status is IncidentStatus.CONTAINED
    resolved = former.resolve(incident_id, reason="operator closed", timestamp=TS, now_s=2.0)
    assert resolved is not None and resolved.status is IncidentStatus.RESOLVED
    assert resolved.resolution_reason == "operator closed"


# --------------------------------------------------------------------------- #
# §17 Prioritization
# --------------------------------------------------------------------------- #
def test_priority_weights_sum_to_one() -> None:
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_priority_score_breakdown_is_explainable() -> None:
    engine = PriorityEngine()
    alert = engine.score(
        severity=Severity.CRITICAL,
        evidence=EvidenceStrength.STRONG,
        metric="battery_soc",
    )
    assert alert.level is Priority.CRITICAL
    assert alert.score == pytest.approx(0.75)
    assert set(alert.components) == {"severity", "evidence", "criticality", "scope", "correlation", "persistence"}
    assert alert.rationale


def test_priority_bands_low_and_high() -> None:
    engine = PriorityEngine()
    low = engine.score(severity=Severity.LOW, evidence=EvidenceStrength.WEAK, metric="payload_images_captured")
    assert low.level is Priority.LOW
    assert low.score == pytest.approx(0.1775)
    high = engine.score(severity=Severity.HIGH, evidence=EvidenceStrength.MODERATE, metric="thermal_temperature_k")
    assert high.level is Priority.HIGH


def test_priority_components_are_clamped() -> None:
    alert = PriorityEngine().score(
        severity=Severity.MEDIUM,
        evidence=EvidenceStrength.WEAK,
        metric="battery_soc",
        affected_subsystem_count=6,
        correlation_count=10,
        persistence_count=10,
    )
    # ``components`` stores the weighted contributions, so raw components are
    # clamped to 1.0 and then scaled by their documented weight.
    assert alert.components["scope"] == pytest.approx(0.10)
    assert alert.components["correlation"] == pytest.approx(0.10)
    assert alert.components["persistence"] == pytest.approx(0.05)


def test_alert_priority_score_is_bounded() -> None:
    with pytest.raises(ValidationError):
        AlertPriority(score=1.5)


# --------------------------------------------------------------------------- #
# §20-22 Evaluation metrics
# --------------------------------------------------------------------------- #
def test_evaluation_metrics_and_data_quality_exclusion() -> None:
    ground_truth = GroundTruth(
        faults=[
            FaultWindow(SubsystemName.POWER, "LOW_BATTERY", 0.0, 10.0),
            FaultWindow(SubsystemName.THERMAL, "THERMAL_OVERHEAT", 0.0, 10.0),
        ],
        nominals=[NominalWindow(20.0, 30.0), NominalWindow(40.0, 50.0)],
    )
    anomalies = [
        _anomaly("battery_soc", subsystem=SubsystemName.POWER, at_s=5.0),
        _anomaly("generation_w", subsystem=SubsystemName.POWER, at_s=25.0),
        _anomaly(
            "battery_soc",
            subsystem=SubsystemName.POWER,
            at_s=45.0,
            anomaly_class=AnomalyClass.DATA_QUALITY_ANOMALY,
        ),
    ]
    metrics = evaluate(anomalies, ground_truth)
    assert (metrics.true_positives, metrics.false_positives) == (1, 1)
    assert (metrics.true_negatives, metrics.false_negatives) == (1, 1)
    assert metrics.precision == pytest.approx(0.5)
    assert metrics.recall == pytest.approx(0.5)
    assert metrics.f1 == pytest.approx(0.5)
    assert metrics.false_alarm_rate == pytest.approx(0.5)
    assert metrics.missed_detection_rate == pytest.approx(0.5)
    assert metrics.detection_latency_s == pytest.approx(5.0)


def test_evaluation_without_ground_truth_has_no_metrics() -> None:
    service = IntelligenceService()
    run = service.run(_stream(), spacecraft_id=SPACECRAFT)
    assert run.metrics.true_positives == 0
    assert run.metrics.detection_latency_s is None


# --------------------------------------------------------------------------- #
# §23 Benchmark record
# --------------------------------------------------------------------------- #
def test_benchmark_record_separates_execution_metadata() -> None:
    service = IntelligenceService()
    stream = _stream()
    run = service.run(stream, spacecraft_id=SPACECRAFT, scenario="bench", measure_duration=True)
    record = build_benchmark_record(
        scenario="bench",
        service=service,
        run=run,
        initial_state={"battery_soc": 0.9},
        injected_faults=["LOW_BATTERY"],
        record_count=len(stream),
    )
    assert record.synthetic is True
    assert record.record_count == len(stream)
    assert record.config["baseline_mode"] == "static"
    assert record.detector_config["baseline_mode"] == "static"
    assert record.execution["measured"] is True
    assert record.execution["duration_s"] is not None
    assert record.detected_anomalies == [a.metric for a in service.anomalies]
    assert record.ground_truth == run.ground_truth_faults


def test_intelligence_config_rejects_bad_baseline_mode() -> None:
    with pytest.raises(ValueError):
        IntelligenceConfig(baseline_mode="magic")


# --------------------------------------------------------------------------- #
# §24 Replay
# --------------------------------------------------------------------------- #
def test_replay_is_reproducible() -> None:
    first = replay(_stream(), spacecraft_id=SPACECRAFT, scenario="replay")
    second = replay(_stream(), spacecraft_id=SPACECRAFT, scenario="replay")
    assert is_reproducible(first, second)
    assert replay_signature(first) == replay_signature(second)
    assert any(a.metric == "battery_soc" for a in first.anomalies)


def test_service_run_is_deterministic_and_duration_is_opt_in() -> None:
    first = IntelligenceService().run(_stream(), spacecraft_id=SPACECRAFT)
    second = IntelligenceService().run(_stream(), spacecraft_id=SPACECRAFT)
    assert (first.record_count, first.anomaly_count, first.incident_count) == (
        second.record_count,
        second.anomaly_count,
        second.incident_count,
    )
    assert first.deterministic is True
    assert first.duration_s is None and second.duration_s is None


# --------------------------------------------------------------------------- #
# §25 Events
# --------------------------------------------------------------------------- #
def test_service_emits_only_intelligence_events() -> None:
    bus = EventBus(trace_id=new_ulid(), persist=False)
    IntelligenceService(bus=bus).run(_stream(), spacecraft_id=SPACECRAFT)
    events = bus.events()
    assert events
    assert all(e.source.subsystem.value == "INTELLIGENCE" for e in events)
    types = {e.type.value for e in events}
    assert "ANOMALY_DETECTED" in types
    assert "ACTION_EXECUTED" not in types
    assert "COMMAND_EXECUTED" not in types


# --------------------------------------------------------------------------- #
# §26 Persistence repository
# --------------------------------------------------------------------------- #
def test_repository_persists_and_filters_anomalies(session) -> None:  # noqa: ANN001
    repo = IntelligenceRepository(session)
    repo.record_anomaly(
        _anomaly("battery_soc", subsystem=SubsystemName.POWER, severity=Severity.HIGH, anomaly_id="AN-1")
    )
    repo.record_anomaly(
        _anomaly("thermal_temperature_k", subsystem=SubsystemName.THERMAL, severity=Severity.MEDIUM, anomaly_id="AN-2")
    )
    assert len(repo.anomalies()) == 2
    assert [r.anomaly_id for r in repo.anomalies(subsystem="POWER")] == ["AN-1"]
    assert [r.anomaly_id for r in repo.anomalies(severity="HIGH")] == ["AN-1"]


def test_repository_persists_correlations_and_incidents(session) -> None:  # noqa: ANN001
    repo = IntelligenceRepository(session)
    repo.record_correlation(
        Correlation(
            correlation_id="C-1",
            spacecraft_id=SPACECRAFT,
            kind=CorrelationKind.SIMULTANEOUS,
            anomaly_ids=["AN-1"],
            subsystems=[SubsystemName.POWER],
            metrics=["battery_soc"],
            severity=Severity.HIGH,
        ),
        timestamp=TS,
    )
    repo.record_incident(_incident("INC-1"))
    assert [r.correlation_id for r in repo.correlations(kind="SIMULTANEOUS")] == ["C-1"]
    assert [r.incident_id for r in repo.incidents(status="OPEN")] == ["INC-1"]
    assert repo.get_incident("INC-1") is not None


def test_repository_persists_runs_and_benchmarks(session) -> None:  # noqa: ANN001
    repo = IntelligenceRepository(session)
    repo.record_run(IntelligenceRun(run_id="RUN-1", spacecraft_id=SPACECRAFT, scenario="s", timestamp=TS))
    repo.record_benchmark(BenchmarkRecord(experiment_id="B-1", scenario="s"), timestamp=TS)
    assert repo.get_run("RUN-1") is not None
    assert [r.experiment_id for r in repo.benchmarks(scenario="s")] == ["B-1"]


# --------------------------------------------------------------------------- #
# §27 API (read-only surface over persisted artifacts)
# --------------------------------------------------------------------------- #
@pytest.fixture()
def client(app, session) -> TestClient:  # noqa: ANN001
    """A FastAPI test client wired to the in-memory app/session fixtures."""
    fastapi_app = create_app()
    fastapi_app.dependency_overrides[get_application] = lambda: app
    fastapi_app.dependency_overrides[get_db] = lambda: session
    fastapi_app.dependency_overrides[get_twin_service] = lambda: app.twin_service
    with TestClient(fastapi_app) as c:
        yield c
    fastapi_app.dependency_overrides.clear()


def test_api_lists_and_filters_anomalies(client, session) -> None:  # noqa: ANN001
    repo = IntelligenceRepository(session)
    repo.record_anomaly(_anomaly("battery_soc", subsystem=SubsystemName.POWER, anomaly_id="AN-1"))
    repo.record_anomaly(_anomaly("thermal_temperature_k", subsystem=SubsystemName.THERMAL, anomaly_id="AN-2"))
    assert len(client.get("/intelligence/anomalies").json()) == 2
    filtered = client.get("/intelligence/anomalies", params={"subsystem": "POWER"}).json()
    assert [a["anomaly_id"] for a in filtered] == ["AN-1"]


def test_api_incident_lookup_and_missing(client, session) -> None:  # noqa: ANN001
    IntelligenceRepository(session).record_incident(_incident("INC-1"))
    assert client.get("/intelligence/incidents/INC-1").status_code == 200
    assert client.get("/intelligence/incidents/missing").status_code == 404


def test_api_alerts_ordered_by_priority(client, session) -> None:  # noqa: ANN001
    repo = IntelligenceRepository(session)
    repo.record_incident(_incident("INC-HI", priority=AlertPriority(level=Priority.HIGH, score=0.6)))
    repo.record_incident(_incident("INC-LO", priority=AlertPriority(level=Priority.LOW, score=0.1)))
    ids = [i["incident_id"] for i in client.get("/intelligence/alerts").json()]
    assert ids[0] == "INC-HI"


def test_api_runs_correlations_and_benchmarks(client, session) -> None:  # noqa: ANN001
    repo = IntelligenceRepository(session)
    repo.record_run(IntelligenceRun(run_id="RUN-1", spacecraft_id=SPACECRAFT, scenario="s", timestamp=TS))
    repo.record_correlation(
        Correlation(
            correlation_id="C-1",
            spacecraft_id=SPACECRAFT,
            kind=CorrelationKind.SIMULTANEOUS,
            anomaly_ids=["AN-1"],
            subsystems=[SubsystemName.POWER],
            metrics=["battery_soc"],
        ),
        timestamp=TS,
    )
    repo.record_benchmark(BenchmarkRecord(experiment_id="B-1", scenario="s"), timestamp=TS)
    assert client.get("/intelligence/runs/RUN-1").status_code == 200
    assert client.get("/intelligence/runs/nope").status_code == 404
    assert client.get("/intelligence/correlations").json()[0]["correlation_id"] == "C-1"
    assert client.get("/intelligence/benchmarks").json()[0]["experiment_id"] == "B-1"


# --------------------------------------------------------------------------- #
# §18-19 Integration boundaries
# --------------------------------------------------------------------------- #
def test_ground_truth_from_windows_is_explicit() -> None:
    ground_truth = ground_truth_from_windows([("POWER", "LOW_BATTERY", 0.0, 10.0)])
    assert len(ground_truth.faults) == 1
    assert ground_truth.faults[0].subsystem is SubsystemName.POWER
    assert ground_truth.faults[0].fault_type == "LOW_BATTERY"
    assert ground_truth.nominals == []


def test_health_snapshot_is_a_read_only_projection() -> None:
    fake = SimpleNamespace(spacecraft_id=SPACECRAFT, health={}, overall_health=None, active_faults=[])
    snapshot = snapshot_health(fake)
    assert snapshot.spacecraft_id == SPACECRAFT
    assert snapshot.as_dict()["overall"] == "UNKNOWN"


def test_active_fault_types_reads_without_mutation() -> None:
    fault = SimpleNamespace(fault_type=SimpleNamespace(value="LOW_BATTERY"))
    fake = SimpleNamespace(active_faults=[fault])
    assert active_fault_types(fake) == ["LOW_BATTERY"]


def test_integration_never_grants_execution_authority() -> None:
    # The intelligence package exposes no execution surface: it only reads twin
    # artefacts and emits intelligence events (AGENTS.md §2, Phase 3 §3).
    import app.intelligence as intelligence

    for name in dir(intelligence):
        assert "execute" not in name.lower()
        assert "command" not in name.lower()


# --------------------------------------------------------------------------- #
# F-OBS-1 regression: anomaly identity generation (§5–§9)
# --------------------------------------------------------------------------- #
# The defect: ``IntelligenceService`` injected its ``_id_factory`` bound method
# (which *returns* the ``new_ulid`` callable) where the engines/signalizer expect a
# zero-argument callable returning an id *string*. The engines then executed
# ``str(factory())`` on the function object, so every anomaly carried the string
# ``"<function new_ulid at 0x...>"``. Because ``anomaly_id`` is the persistence
# primary key, four in-memory anomalies collapsed to one row. These tests pin the
# corrected contract: one generated anomaly -> one unique, valid, persisted row.
_NOMINAL_SAMPLE: dict[str, float] = {
    "orbit_altitude_m": 600_000.0,
    "orbit_phase_rad": 0.5,
    "battery_soc": 0.90,
    "battery_energy_wh": 900.0,
    "generation_w": 120.0,
    "consumption_w": 30.0,
    "thermal_temperature_k": 290.0,
    "comms_latency_s": 0.2,
    "payload_images_captured": 2.0,
}


def _fault_record(
    seq: int, *, dt_s: float = 10.0, **overrides: float
) -> tuple[TelemetryRecord, float, TelemetryQuality]:
    """One deterministic telemetry sample with named metrics overridden."""
    sample = {**_NOMINAL_SAMPLE, **overrides}
    return (_record(sample, sequence=seq), seq * dt_s, TelemetryQuality.VALID)


def _fault_service(**kwargs: object) -> IntelligenceService:
    """A static-baseline intelligence service (deterministic threshold/zscore)."""
    return IntelligenceService(config=IntelligenceConfig(baseline_mode="static"), **kwargs)


@pytest.mark.parametrize("count", [2, 4, 10])
def test_fobs1_anomaly_ids_are_unique(count: int) -> None:
    # §5: N in-memory anomalies must yield N distinct anomaly ids.
    stream = [_fault_record(i, battery_soc=0.55) for i in range(count)]
    service = _fault_service()
    service.run(stream, spacecraft_id=SPACECRAFT)
    anomalies = service.anomalies
    assert len(anomalies) == count
    ids = [a.anomaly_id for a in anomalies]
    assert all(isinstance(i, str) and i for i in ids)
    assert len(set(ids)) == count


def test_fobs1_ids_never_contain_a_function_repr() -> None:
    # §7: a generated id must never be a stringified callable.
    stream = [_fault_record(i, battery_soc=0.55) for i in range(4)]
    service = _fault_service()
    service.run(stream, spacecraft_id=SPACECRAFT)
    for anomaly in service.anomalies:
        assert "<function" not in anomaly.anomaly_id
        assert "new_ulid" not in anomaly.anomaly_id
    for correlation in service.correlations:
        assert "<function" not in correlation.correlation_id
    for incident in service.incidents:
        assert "<function" not in incident.incident_id


def test_fobs1_anomaly_persistence_does_not_collapse(session) -> None:  # noqa: ANN001
    # §6: four in-memory anomalies persist as four distinct, id-matched rows.
    stream = [_fault_record(i, battery_soc=0.55) for i in range(4)]
    service = _fault_service(session=session, persist=True)
    service.run(stream, spacecraft_id=SPACECRAFT)
    session.commit()

    in_memory = service.anomalies
    persisted = IntelligenceRepository(session).anomalies()
    assert len(in_memory) == 4
    assert len(persisted) == 4
    assert len({a.anomaly_id for a in in_memory}) == 4
    assert {r.anomaly_id for r in persisted} == {a.anomaly_id for a in in_memory}


def test_fobs1_correlation_and_incident_references_are_intact() -> None:
    # §8: correlation/incident references must resolve to real, unique identities.
    stream = [
        _fault_record(0),
        _fault_record(1),
        _fault_record(2),
        _fault_record(
            3,
            battery_soc=0.10,
            battery_energy_wh=100.0,
            generation_w=30.0,
            thermal_temperature_k=400.0,
            comms_latency_s=2.0,
        ),
    ]
    service = _fault_service()
    service.run(stream, spacecraft_id=SPACECRAFT)

    anomaly_ids = {a.anomaly_id for a in service.anomalies}
    assert anomaly_ids
    assert len(anomaly_ids) == len(service.anomalies)

    assert service.correlations, "expected a correlation from the multi-metric fault"
    correlation_ids = {c.correlation_id for c in service.correlations}
    assert len(correlation_ids) == len(service.correlations)
    for correlation in service.correlations:
        assert correlation.anomaly_ids
        assert set(correlation.anomaly_ids) <= anomaly_ids

    assert service.incidents, "expected an incident from the multi-metric fault"
    incident_ids = {i.incident_id for i in service.incidents}
    assert len(incident_ids) == len(service.incidents)
    for incident in service.incidents:
        assert set(incident.anomaly_ids) <= anomaly_ids
        assert set(incident.correlation_ids) <= correlation_ids


def test_fobs1_replay_semantics_survive_unique_ids() -> None:
    # §9: identical streams replay to identical semantics (ids may, and do, differ).
    stream = [
        _fault_record(0),
        _fault_record(1),
        _fault_record(2),
        _fault_record(
            3,
            battery_soc=0.10,
            battery_energy_wh=100.0,
            generation_w=30.0,
            thermal_temperature_k=400.0,
            comms_latency_s=2.0,
        ),
    ]
    config = IntelligenceConfig(baseline_mode="static")
    first = replay(stream, config=config, spacecraft_id=SPACECRAFT, scenario="fobs1")
    second = replay(stream, config=config, spacecraft_id=SPACECRAFT, scenario="fobs1")
    assert is_reproducible(first, second)
    assert replay_signature(first) == replay_signature(second)

    first_ids = {a.anomaly_id for a in first.anomalies}
    second_ids = {a.anomaly_id for a in second.anomalies}
    assert len(first_ids) == len(first.anomalies)
    assert len(second_ids) == len(second.anomalies)
    assert first_ids.isdisjoint(second_ids)


@pytest.mark.parametrize("name", scenarios.scenario_names())
def test_fobs1_scenario_ids_are_unique_and_replayable(name: str) -> None:
    # Every frozen Phase 3 §30 scenario must generate unique, valid anomaly ids and
    # remain reproducible (previously every scenario anomaly shared one id).
    first = scenarios.run_intelligence_scenario(name)
    ids = [a["anomaly_id"] for a in first.anomalies]
    assert len(set(ids)) == len(ids)
    assert not any("<function" in i for i in ids)
    second = scenarios.run_intelligence_scenario(name)
    assert first.detection_signature == second.detection_signature
