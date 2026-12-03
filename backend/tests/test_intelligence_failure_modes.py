"""Failure-mode tests for the Phase 3 telemetry-intelligence pipeline (§32).

These tests pin how the deterministic pipeline behaves when it is handed *bad*
inputs: non-finite readings, untrusted telemetry quality verdicts, unknown
metrics, empty streams, and envelope-violating values. The guiding invariants
(AGENTS.md §2, Phase 3 §18/§32) are:

- A non-finite reading is a *data-quality* problem, never spacecraft behaviour.
- A bad reading can never manufacture a physical anomaly.
- A bad reading can never poison the features of later good samples.
- Nothing is dropped silently: unknown metrics are preserved as signals.
- The pipeline fails predictably (deterministic output) and has **no execution
  authority** — it only emits intelligence events, never mutates spacecraft state.
"""
from __future__ import annotations

import math

import pytest

from app.domain.enums import AnomalyClass, Severity, SubsystemName, TelemetryQuality
from app.domain.telemetry import TelemetryRecord
from app.intelligence.service import IntelligenceConfig, IntelligenceService
from app.platform.events import EventBus
from app.platform.ids import new_ulid

TS = "2026-09-18T00:00:00Z"
NOMINAL_SOC = 0.90


def _record(measurements: dict[str, float], *, sequence: int = 0) -> TelemetryRecord:
    return TelemetryRecord(
        telemetry_id=new_ulid(),
        spacecraft_id="SC-FM",
        sequence=sequence,
        timestamp=TS,
        measurements=measurements,
    )


def _service(**kwargs: object) -> IntelligenceService:
    return IntelligenceService(config=IntelligenceConfig(**kwargs))  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# §18/§32: non-finite readings are data-quality, never physical
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_reading_is_data_quality_not_physical(bad: float) -> None:
    svc = _service()
    step = svc.ingest(_record({"battery_soc": bad}), observed_at_s=0.0)
    assert len(step.anomalies) == 1
    anomaly = step.anomalies[0]
    assert anomaly.anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY
    assert anomaly.metric == "battery_soc"
    # A data-quality anomaly carries no physical expectation/deviation.
    assert anomaly.expected is None
    assert anomaly.deviation is None


def test_non_finite_is_forced_invalid_even_when_declared_valid() -> None:
    # The caller asserts VALID, but NaN is not a physical quantity: the signalizer
    # overrides the verdict to INVALID (=> HIGH-severity data-quality anomaly).
    svc = _service()
    step = svc.ingest(
        _record({"battery_soc": float("nan")}),
        observed_at_s=0.0,
        quality=TelemetryQuality.VALID,
    )
    anomaly = step.anomalies[0]
    assert anomaly.anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY
    assert anomaly.severity is Severity.HIGH
    assert anomaly.metadata["quality"] == TelemetryQuality.INVALID.value


def test_non_finite_never_poisons_later_windows() -> None:
    # Regression guard: a NaN must not enter the rolling window and corrupt the
    # features of subsequent *good* samples (which previously produced a spurious
    # ZSCORE physical anomaly).
    svc = _service()
    first = svc.ingest(_record({"battery_soc": float("nan")}), observed_at_s=0.0)
    assert first.anomalies[0].anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY

    for i in range(1, 6):
        step = svc.ingest(_record({"battery_soc": NOMINAL_SOC}), observed_at_s=float(i * 10))
        assert step.anomalies == [], f"good sample {i} produced {step.anomalies}"

    # Every buffered sample stayed finite (the NaN was never stored).
    samples = [v for buf in svc._buffers.values() for v in buf.samples()]
    assert samples and all(math.isfinite(v) for v in samples)


def test_real_fault_after_non_finite_is_still_detected() -> None:
    # The hardening must not silence genuine detection: a real battery collapse
    # after a bad reading is still a physical anomaly.
    svc = _service()
    svc.ingest(_record({"battery_soc": float("nan")}), observed_at_s=0.0)
    step = svc.ingest(_record({"battery_soc": 0.10}), observed_at_s=10.0)
    assert step.anomalies
    assert step.anomalies[0].anomaly_class is AnomalyClass.PHYSICAL_ANOMALY


# --------------------------------------------------------------------------- #
# §18: untrusted telemetry verdicts classify as data-quality, with severity map
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("quality", "severity"),
    [
        (TelemetryQuality.MISSING, Severity.MEDIUM),
        (TelemetryQuality.STALE, Severity.MEDIUM),
        (TelemetryQuality.OUT_OF_RANGE, Severity.HIGH),
        (TelemetryQuality.INVALID, Severity.HIGH),
    ],
)
def test_untrusted_quality_is_data_quality_with_documented_severity(
    quality: TelemetryQuality, severity: Severity
) -> None:
    svc = _service()
    step = svc.ingest(_record({"thermal_temperature_k": 290.0}), observed_at_s=0.0, quality=quality)
    anomaly = step.anomalies[0]
    assert anomaly.anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY
    assert anomaly.severity is severity
    assert anomaly.metadata["quality"] == quality.value


def test_untrusted_quality_beats_envelope_violation() -> None:
    # An absurd value *declared* untrusted is a data-quality problem, never physical.
    svc = _service()
    step = svc.ingest(_record({"battery_soc": 9999.0}), observed_at_s=0.0, quality=TelemetryQuality.INVALID)
    assert {a.anomaly_class for a in step.anomalies} == {AnomalyClass.DATA_QUALITY_ANOMALY}


def test_out_of_envelope_declared_valid_is_honoured_as_physical() -> None:
    # Asymmetry (documented): a *finite* value the caller asserts VALID is honoured
    # as a physical measurement, whereas a non-finite value is forcibly INVALID.
    svc = _service()
    step = svc.ingest(_record({"battery_soc": 5.0}), observed_at_s=0.0, quality=TelemetryQuality.VALID)
    assert step.anomalies
    assert step.anomalies[0].anomaly_class is AnomalyClass.PHYSICAL_ANOMALY


# --------------------------------------------------------------------------- #
# §32: nothing is dropped silently; unknown metrics are preserved
# --------------------------------------------------------------------------- #
def test_unknown_metric_is_preserved_but_never_thresholded() -> None:
    svc = _service()
    step = svc.ingest(_record({"mystery_metric": 42.0}), observed_at_s=0.0)
    assert len(step.signals) == 1
    signal = step.signals[0]
    assert signal.metric == "mystery_metric"
    assert signal.subsystem is SubsystemName.PAYLOAD  # documented fallback
    assert signal.unit == ""
    # No engineering threshold exists for it, and a single sample cannot fire the
    # statistical detectors, so nothing is invented.
    assert step.anomalies == []


def test_signals_are_emitted_in_deterministic_metric_order() -> None:
    svc = _service()
    step = svc.ingest(
        _record({"thermal_temperature_k": 290.0, "battery_soc": 0.9, "generation_w": 120.0}),
        observed_at_s=0.0,
    )
    assert [s.metric for s in step.signals] == ["battery_soc", "generation_w", "thermal_temperature_k"]


# --------------------------------------------------------------------------- #
# §32: empty / trivial streams fail predictably
# --------------------------------------------------------------------------- #
def test_empty_stream_is_quiet_and_deterministic() -> None:
    run = _service().run([], spacecraft_id="SC-FM", scenario="empty")
    assert run.record_count == 0
    assert run.signal_count == 0
    assert run.anomaly_count == 0
    assert run.correlation_count == 0
    assert run.incident_count == 0
    # Wall-clock metadata is absent unless explicitly requested (determinism).
    assert run.duration_s is None


def test_empty_record_produces_no_signals() -> None:
    svc = _service()
    step = svc.ingest(_record({}), observed_at_s=0.0)
    assert step.signals == []
    assert step.anomalies == []


def test_duration_is_opt_in_and_kept_out_of_the_deterministic_result() -> None:
    stream = [(_record({"battery_soc": NOMINAL_SOC}, sequence=i), float(i * 10), TelemetryQuality.VALID)
              for i in range(3)]
    run = _service().run(stream, spacecraft_id="SC-FM", measure_duration=True)
    assert run.duration_s is not None
    assert run.deterministic is True
    assert run.synthetic is True


# --------------------------------------------------------------------------- #
# §32: no execution authority — the pipeline only emits intelligence events
# --------------------------------------------------------------------------- #
def test_pipeline_emits_only_intelligence_events(monkeypatch: pytest.MonkeyPatch) -> None:
    bus = EventBus(trace_id=new_ulid(), persist=False)
    svc = _service()
    svc.bus = bus
    svc.ingest(_record({"battery_soc": 0.10}), observed_at_s=0.0)
    events = bus.events()
    assert events, "expected at least one intelligence event"
    assert all(e.source.subsystem.value == "INTELLIGENCE" for e in events)
    # Nothing here can reach the Execution Gate; no authority-bearing event exists.
    assert all("GATE" not in e.type.value and "EXECUT" not in e.type.value for e in events)


def test_identical_bad_input_is_reproducible() -> None:
    def signature() -> list[tuple[str, str, str]]:
        svc = _service()
        step = svc.ingest(_record({"battery_soc": float("nan")}), observed_at_s=0.0)
        return [(a.metric, a.anomaly_class.value, a.severity.value) for a in step.anomalies]

    assert signature() == signature() == [("battery_soc", "DATA_QUALITY_ANOMALY", "HIGH")]
