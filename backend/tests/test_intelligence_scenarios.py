"""Tests for the Phase 3 §30–§31 deterministic intelligence scenarios (A–G).

These tests pin the *deterministic* behaviour of the telemetry-intelligence
pipeline end-to-end: a healthy stream must stay quiet, each injected fault must be
detected with the documented detectors/classes, the temporal correlation kinds must
be reachable, and every scenario must be byte-for-byte reproducible (modulo ids).
"""
from __future__ import annotations

import json

import pytest

from app.intelligence.scenarios import (
    IntelScenarioRun,
    ScenarioStep,
    run_false_positive_suite,
    run_intelligence_scenario,
    scenario_names,
)


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
def test_scenario_registry_is_deterministic() -> None:
    expected = [
        "intel_battery_fault",
        "intel_data_quality",
        "intel_escalation",
        "intel_multi_metric_correlation",
        "intel_nominal",
        "intel_persistence",
        "intel_thermal_fault",
    ]
    assert scenario_names() == expected
    assert scenario_names() == scenario_names()


def test_unknown_scenario_raises() -> None:
    with pytest.raises(ValueError):
        run_intelligence_scenario("intel_does_not_exist")


def test_scenario_step_defaults() -> None:
    step = ScenarioStep(measurements={"battery_soc": 0.9})
    assert step.dt_s == 10.0
    assert step.quality.value == "VALID"


# --------------------------------------------------------------------------- #
# §30 A–G: per-scenario behaviour
# --------------------------------------------------------------------------- #
def test_nominal_stays_healthy() -> None:
    run = run_intelligence_scenario("intel_nominal")
    assert run.anomalies == []
    assert run.correlations == []
    assert run.incidents == []
    assert run.event_types == []
    assert run.metrics["false_positives"] == 0


def test_battery_fault_threshold_and_zscore_agree() -> None:
    run = run_intelligence_scenario("intel_battery_fault")
    detectors = {a["detector"] for a in run.anomalies}
    assert "THRESHOLD" in detectors
    assert "ZSCORE" in detectors
    assert {a["subsystem"] for a in run.anomalies} == {"POWER"}
    assert {a["anomaly_class"] for a in run.anomalies} == {"PHYSICAL_ANOMALY"}
    assert max(i["severity"] for i in run.incidents) == "CRITICAL"
    assert "INCIDENT_OPENED" in run.event_types


def test_thermal_fault_crosses_overheat_bound() -> None:
    run = run_intelligence_scenario("intel_thermal_fault")
    assert {a["subsystem"] for a in run.anomalies} == {"THERMAL"}
    assert "THRESHOLD" in {a["detector"] for a in run.anomalies}
    assert {a["anomaly_class"] for a in run.anomalies} == {"PHYSICAL_ANOMALY"}
    assert run.incidents and run.incidents[0]["primary_subsystem"] == "THERMAL"
    assert run.metrics["recall"] == 1.0


def test_multi_metric_correlation_forms_simultaneous() -> None:
    run = run_intelligence_scenario("intel_multi_metric_correlation")
    subsystems = {a["subsystem"] for a in run.anomalies}
    assert {"POWER", "THERMAL", "COMMUNICATION"} <= subsystems
    kinds = {c["kind"] for c in run.correlations}
    assert "SIMULTANEOUS" in kinds
    assert "CORRELATION_DETECTED" in run.event_types


def test_persistence_fires_persistence_detector() -> None:
    run = run_intelligence_scenario("intel_persistence")
    assert {a["detector"] for a in run.anomalies} == {"PERSISTENCE"}
    assert {a["anomaly_class"] for a in run.anomalies} == {"PHYSICAL_ANOMALY"}
    assert {a["subsystem"] for a in run.anomalies} == {"POWER"}
    assert run.incidents


def test_data_quality_never_physical() -> None:
    run = run_intelligence_scenario("intel_data_quality")
    assert run.anomalies
    assert {a["anomaly_class"] for a in run.anomalies} == {"DATA_QUALITY_ANOMALY"}
    assert "DATA_QUALITY_ALERT" in run.event_types
    # A data-quality issue must never be reported as a physical anomaly.
    assert "ANOMALY_DETECTED" not in run.event_types


def test_escalation_incident_reaches_critical() -> None:
    run = run_intelligence_scenario("intel_escalation")
    assert run.incidents
    assert max(i["severity"] for i in run.incidents) == "CRITICAL"
    assert "INCIDENT_ESCALATED" in run.event_types
    assert run.correlations


# --------------------------------------------------------------------------- #
# §13/§30: temporal correlation kinds are reachable in a streaming run.
# Regression guard for the service-level rolling-window correlation fix.
# --------------------------------------------------------------------------- #
def test_temporal_correlation_is_reachable() -> None:
    temporal = {"REPEATED", "ESCALATING", "FOLLOWED_BY", "NEAR_SIMULTANEOUS"}
    observed: set[str] = set()
    for name in scenario_names():
        observed |= {c["kind"] for c in run_intelligence_scenario(name).correlations}
    assert observed & temporal, f"no temporal correlation formed: {observed}"


def test_persistence_scenario_forms_repeated_correlation() -> None:
    run = run_intelligence_scenario("intel_persistence")
    assert {"REPEATED", "ESCALATING"} & {c["kind"] for c in run.correlations}


# --------------------------------------------------------------------------- #
# Reproducibility + machine-readability (every scenario)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", scenario_names())
def test_scenario_run_is_reproducible(name: str) -> None:
    first = run_intelligence_scenario(name)
    second = run_intelligence_scenario(name)
    # The id-free detection signature must match exactly across runs.
    assert first.detection_signature == second.detection_signature
    assert first.metrics == second.metrics
    assert first.event_types == second.event_types


@pytest.mark.parametrize("name", scenario_names())
def test_scenario_record_is_machine_readable(name: str) -> None:
    run = run_intelligence_scenario(name)
    assert isinstance(run, IntelScenarioRun)
    assert run.synthetic is True
    assert run.scenario == name
    # The whole record must serialise to JSON without a custom encoder.
    payload = {
        "scenario": run.scenario,
        "run": run.run,
        "metrics": run.metrics,
        "anomalies": run.anomalies,
        "correlations": run.correlations,
        "incidents": run.incidents,
        "event_types": run.event_types,
        "ground_truth": run.ground_truth,
    }
    encoded = json.dumps(payload)
    assert json.loads(encoded)["scenario"] == name
    # Ground truth is explicit and separate from the detections.
    assert set(run.ground_truth) == {"faults", "nominals"}


# --------------------------------------------------------------------------- #
# §31: false-positive guard
# --------------------------------------------------------------------------- #
def test_false_positive_suite_is_quiet() -> None:
    report = run_false_positive_suite()
    assert set(report) == {"benign_oscillation", "benign_slow_drift", "benign_recovery_spike"}
    for name, outcome in report.items():
        assert outcome["anomalies"] == 0, f"{name} produced anomalies"
        assert outcome["incidents"] == 0, f"{name} produced incidents"
        assert outcome["correlations"] == 0, f"{name} produced correlations"
        assert outcome["metrics"]["false_positives"] == 0


# --------------------------------------------------------------------------- #
# §20–§22: ground-truth metrics are computed for injected-fault scenarios
# --------------------------------------------------------------------------- #
def test_fault_scenarios_detect_ground_truth() -> None:
    for name in ("intel_battery_fault", "intel_thermal_fault", "intel_escalation"):
        metrics = run_intelligence_scenario(name).metrics
        assert metrics["true_positives"] >= 1
        assert metrics["recall"] == 1.0
        assert metrics["precision"] == 1.0
        assert metrics["detection_latency_s"] is not None


def test_data_quality_record_does_not_count_as_physical() -> None:
    metrics = run_intelligence_scenario("intel_data_quality").metrics
    # No fault was injected and none fabricated: no physical TP/FP, only a TN.
    assert metrics["true_positives"] == 0
    assert metrics["false_positives"] == 0
    assert metrics["true_negatives"] == 1
