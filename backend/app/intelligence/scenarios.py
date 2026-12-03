"""Phase 3 §30 deterministic intelligence scenarios (A–G) and their runner.

Each scenario drives one *fresh* :class:`IntelligenceService` through a fixed,
deterministic sequence of ``(measurements, Δt, quality)`` telemetry records and
records the produced anomalies, correlations, incidents, events and detection
metrics as a machine-readable :class:`IntelScenarioRun`.

The seven scenarios deliberately exercise every deterministic code path of the
telemetry intelligence pipeline (§9–§22):

- **A. intel_nominal**            — healthy telemetry; *no* anomaly, *no* incident
                                    (a false-positive guard).
- **B. intel_battery_fault**      — battery SOC crosses the documented warning and
                                    critical bounds (THRESHOLD + ZSCORE fusion).
- **C. intel_thermal_fault**      — temperature crosses the overheat bound; two
                                    independent detectors agree (evidence STRONG).
- **D. intel_multi_metric_correlation** — simultaneous cross-subsystem anomalies
                                    (POWER + THERMAL + COMMUNICATION) form a
                                    SIMULTANEOUS correlation and strengthen evidence.
- **E. intel_persistence**        — a sustained deviation just beyond the baseline
                                    band fires PERSISTENCE (not a single noisy read).
- **F. intel_data_quality**       — a non-VALID telemetry sample becomes a
                                    DATA_QUALITY_ANOMALY and *never* a physical one.
- **G. intel_escalation**         — a drifting metric escalates an incident
                                    MEDIUM -> HIGH -> CRITICAL and forms an
                                    ESCALATING temporal correlation.

Everything is synthetic by construction (AGENTS.md §2.16–17): these are research
runs over a deterministic twin, not flight telemetry, and every run carries
``synthetic=True``. No scenario consults wall-clock time, randomness, or an LLM,
and none touches the Execution Gate or mutates spacecraft state.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.enums import SubsystemName, TelemetryQuality
from app.domain.telemetry import TelemetryRecord
from app.intelligence.evaluation import FaultWindow, GroundTruth, NominalWindow
from app.intelligence.models import IntelligenceRun
from app.intelligence.service import IntelligenceConfig, IntelligenceService
from app.platform.events import EventBus
from app.platform.ids import new_ulid

#: Canonical ISO-8601 UTC timestamp for every synthetic scenario record. A single
#: fixed timestamp keeps every run deterministic (no wall-clock involvement).
_TS = "2026-09-18T00:00:00Z"
_SPACECRAFT = "SC-INTEL"

#: Nominal engineering values (synthetic twin nominal; mirrors docs/DATA_MODEL.md).
_NOMINAL: dict[str, float] = {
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


@dataclass(frozen=True)
class ScenarioStep:
    """One deterministic telemetry record of an intelligence scenario."""

    measurements: dict[str, float]
    dt_s: float = 10.0
    quality: TelemetryQuality = TelemetryQuality.VALID


@dataclass
class IntelScenarioRun:
    """Machine-readable record of one deterministic intelligence scenario run."""

    scenario: str
    description: str
    spacecraft_id: str
    synthetic: bool = True
    steps: list[dict[str, object]] = field(default_factory=list)
    run: dict[str, object] = field(default_factory=dict)
    metrics: dict[str, object] = field(default_factory=dict)
    anomalies: list[dict[str, object]] = field(default_factory=list)
    correlations: list[dict[str, object]] = field(default_factory=list)
    incidents: list[dict[str, object]] = field(default_factory=list)
    event_types: list[str] = field(default_factory=list)
    ground_truth: dict[str, object] = field(default_factory=dict)
    #: Id-free detection signature; two identical scenario runs share it exactly.
    detection_signature: tuple = ()


# --------------------------------------------------------------------------- #
# Deterministic sample builders
# --------------------------------------------------------------------------- #
def _nominal(k: int = 0) -> dict[str, float]:
    """A nominal sample with tiny, deterministic, in-tolerance variation.

    Every value stays inside its 3-sigma baseline band and inside every documented
    engineering threshold, so a healthy stream must produce *no* anomaly.
    """
    return {
        "orbit_altitude_m": 600_000.0 + (k % 3) * 10.0,
        "orbit_phase_rad": 0.5 + (k % 2) * 0.01,
        "battery_soc": 0.90 - (k % 2) * 0.005,
        "battery_energy_wh": 900.0 - (k % 2) * 5.0,
        "generation_w": 120.0 + (k % 3) * 2.0,
        "consumption_w": 30.0 + (k % 2) * 1.0,
        "thermal_temperature_k": 290.0 + (k % 3) * 1.0,
        "comms_latency_s": 0.2 + (k % 2) * 0.01,
        "payload_images_captured": 2.0 + (k % 2) * 1.0,
    }


def _with(**overrides: float) -> dict[str, float]:
    """A nominal sample with the named metrics overridden."""
    return {**_NOMINAL, **overrides}


def _nominal_steps(count: int, *, dt_s: float = 10.0) -> list[ScenarioStep]:
    """``count`` deterministic nominal steps."""
    return [ScenarioStep(measurements=_nominal(k), dt_s=dt_s) for k in range(count)]


# --------------------------------------------------------------------------- #
# Scenario definitions (A–G)
# --------------------------------------------------------------------------- #
def _scenario_a() -> list[ScenarioStep]:
    """A. Nominal: a healthy stream produces no anomaly and no incident."""
    return _nominal_steps(12)


def _scenario_b() -> list[ScenarioStep]:
    """B. Battery: SOC crosses warning then critical bounds (POWER)."""
    return [
        *_nominal_steps(5),
        ScenarioStep(measurements=_with(battery_soc=0.28, battery_energy_wh=280.0)),
        ScenarioStep(measurements=_with(battery_soc=0.10, battery_energy_wh=100.0)),
    ]


def _scenario_c() -> list[ScenarioStep]:
    """C. Thermal: temperature crosses the overheat bound (THERMAL)."""
    return [*_nominal_steps(5), ScenarioStep(measurements=_with(thermal_temperature_k=400.0))]


def _scenario_d() -> list[ScenarioStep]:
    """D. Correlation: simultaneous cross-subsystem anomalies."""
    return [
        *_nominal_steps(5),
        ScenarioStep(
            measurements=_with(
                battery_soc=0.10,
                battery_energy_wh=100.0,
                generation_w=30.0,
                thermal_temperature_k=400.0,
                comms_latency_s=2.0,
            )
        ),
    ]


def _scenario_e() -> list[ScenarioStep]:
    """E. Persistence: a sustained deviation just beyond the baseline band."""
    sustained = [ScenarioStep(measurements=_with(generation_w=90.0)) for _ in range(4)]
    return [*_nominal_steps(3), *sustained]


def _scenario_f() -> list[ScenarioStep]:
    """F. Data quality: a non-VALID sample is a DATA_QUALITY_ANOMALY, not physical."""
    invalid = ScenarioStep(measurements=_nominal(0), quality=TelemetryQuality.OUT_OF_RANGE)
    return [*_nominal_steps(3), invalid, *_nominal_steps(2)]


def _scenario_g() -> list[ScenarioStep]:
    """G. Escalation: a drifting metric escalates an incident MEDIUM->HIGH->CRITICAL."""
    return [
        ScenarioStep(measurements=_with(generation_w=120.0)),
        ScenarioStep(measurements=_with(generation_w=120.0)),
        ScenarioStep(measurements=_with(generation_w=110.0)),
        ScenarioStep(measurements=_with(generation_w=95.0)),
        ScenarioStep(measurements=_with(generation_w=80.0)),
        ScenarioStep(measurements=_with(generation_w=70.0)),
        ScenarioStep(measurements=_with(generation_w=55.0)),
        ScenarioStep(measurements=_with(generation_w=30.0)),
    ]


_SCENARIOS: dict[str, tuple[str, list[ScenarioStep], GroundTruth]] = {
    "intel_nominal": (
        "Healthy telemetry yields no anomaly and no incident (false-positive guard).",
        _scenario_a(),
        GroundTruth(faults=[], nominals=[NominalWindow(0.0, 110.0)]),
    ),
    "intel_battery_fault": (
        "Battery SOC crosses warning then critical bounds; THRESHOLD and ZSCORE agree.",
        _scenario_b(),
        GroundTruth(
            faults=[FaultWindow(SubsystemName.POWER, "LOW_BATTERY", 45.0, 65.0)],
            nominals=[NominalWindow(0.0, 40.0)],
        ),
    ),
    "intel_thermal_fault": (
        "Temperature crosses the overheat bound; two detectors agree (evidence STRONG).",
        _scenario_c(),
        GroundTruth(
            faults=[FaultWindow(SubsystemName.THERMAL, "THERMAL_OVERHEAT", 45.0, 55.0)],
            nominals=[NominalWindow(0.0, 40.0)],
        ),
    ),
    "intel_multi_metric_correlation": (
        "Simultaneous POWER/THERMAL/COMMUNICATION anomalies form a SIMULTANEOUS correlation.",
        _scenario_d(),
        GroundTruth(
            faults=[
                FaultWindow(SubsystemName.POWER, "POWER_GENERATION_DROP", 45.0, 55.0),
                FaultWindow(SubsystemName.THERMAL, "THERMAL_OVERHEAT", 45.0, 55.0),
                FaultWindow(SubsystemName.COMMUNICATION, "COMMUNICATION_LOSS", 45.0, 55.0),
            ],
            nominals=[NominalWindow(0.0, 40.0)],
        ),
    ),
    "intel_persistence": (
        "A sustained deviation beyond the baseline band fires PERSISTENCE, not a spike.",
        _scenario_e(),
        GroundTruth(
            faults=[FaultWindow(SubsystemName.POWER, "POWER_GENERATION_DROP", 45.0, 65.0)],
            nominals=[NominalWindow(0.0, 20.0)],
        ),
    ),
    "intel_data_quality": (
        "A non-VALID telemetry sample is a DATA_QUALITY_ANOMALY, never a physical one.",
        _scenario_f(),
        GroundTruth(faults=[], nominals=[NominalWindow(0.0, 60.0)]),
    ),
    "intel_escalation": (
        "A drifting metric escalates an incident MEDIUM->HIGH->CRITICAL (ESCALATING correlation).",
        _scenario_g(),
        GroundTruth(
            faults=[FaultWindow(SubsystemName.POWER, "POWER_GENERATION_DROP", 45.0, 75.0)],
            nominals=[NominalWindow(0.0, 40.0)],
        ),
    ),
}


def scenario_names() -> list[str]:
    """Return the sorted intelligence scenario names (deterministic registry view)."""
    return sorted(_SCENARIOS)


# --------------------------------------------------------------------------- #
# Runner
# --------------------------------------------------------------------------- #
def _build_stream(steps: list[ScenarioStep]) -> list[tuple[TelemetryRecord, float, TelemetryQuality]]:
    """Turn scenario steps into a deterministic ``(record, observed_at_s, quality)`` stream."""
    stream: list[tuple[TelemetryRecord, float, TelemetryQuality]] = []
    at_s = 0.0
    for sequence, step in enumerate(steps):
        record = TelemetryRecord(
            telemetry_id=new_ulid(),
            spacecraft_id=_SPACECRAFT,
            sequence=sequence,
            timestamp=_TS,
            measurements=step.measurements,
        )
        stream.append((record, at_s, step.quality))
        at_s += step.dt_s
    return stream


def _signature(service: IntelligenceService) -> tuple:
    """Id-free signature of a scenario's detections (reproducible comparison)."""
    anomalies = tuple(
        sorted(
            (a.metric, a.subsystem.value, a.detector.value, a.severity.value, a.evidence.value, a.observed_at_s)
            for a in service.anomalies
        )
    )
    correlations = tuple(
        sorted((c.kind.value, tuple(sorted(c.metrics)), round(c.time_span_s, 6)) for c in service.correlations)
    )
    incidents = tuple(
        sorted(
            (
                i.primary_subsystem.value,
                i.primary_metric,
                i.severity.value,
                i.priority.level.value,
                i.status.value,
            )
            for i in service.incidents
        )
    )
    return (anomalies, correlations, incidents)


def _comparable_run(run: IntelligenceRun) -> dict[str, object]:
    """Run fields that must be identical across replays (ids/timing excluded)."""
    data = run.model_dump(mode="json")
    for volatile in ("run_id", "timestamp", "duration_s"):
        data.pop(volatile, None)
    return data


def run_intelligence_scenario(name: str) -> IntelScenarioRun:
    """Run one deterministic intelligence scenario and record its outcome."""
    if name not in _SCENARIOS:
        raise ValueError(f"unknown intelligence scenario '{name}'")
    description, steps, ground_truth = _SCENARIOS[name]

    bus = EventBus(trace_id=f"intel-scenario:{name}", persist=False)
    service = IntelligenceService(config=IntelligenceConfig(baseline_mode="static"), bus=bus)
    stream = _build_stream(steps)
    run = service.run(
        stream,
        spacecraft_id=_SPACECRAFT,
        scenario=name,
        ground_truth=ground_truth,
    )

    record = IntelScenarioRun(
        scenario=name,
        description=description,
        spacecraft_id=_SPACECRAFT,
        steps=[
            {
                "sequence": index,
                "observed_at_s": observed_at_s,
                "quality": quality.value,
                "measurements": {k: v for k, v in sorted(steps[index].measurements.items())},
            }
            for index, (_, observed_at_s, quality) in enumerate(stream)
        ],
        run=_comparable_run(run),
        metrics=run.metrics.model_dump(mode="json"),
        anomalies=[a.model_dump(mode="json") for a in service.anomalies],
        correlations=[c.model_dump(mode="json") for c in service.correlations],
        incidents=[i.model_dump(mode="json") for i in service.incidents],
        event_types=sorted({e.type.value for e in bus.events()}),
        ground_truth=ground_truth.as_dict(),
        detection_signature=_signature(service),
    )
    return record


# --------------------------------------------------------------------------- #
# §31 False-positive guard streams
# --------------------------------------------------------------------------- #
def _benign_oscillation() -> list[ScenarioStep]:
    """Benign, in-tolerance oscillation around nominal (must yield no anomaly)."""
    steps: list[ScenarioStep] = []
    for k in range(10):
        swing = 1.0 if k % 2 == 0 else -1.0
        steps.append(
            ScenarioStep(
                measurements={
                    "battery_soc": 0.90 + swing * 0.01,
                    "battery_energy_wh": 900.0 + swing * 8.0,
                    "generation_w": 120.0 + swing * 6.0,
                    "consumption_w": 30.0 + swing * 3.0,
                    "thermal_temperature_k": 290.0 + swing * 2.0,
                    "comms_latency_s": 0.2 + swing * 0.02,
                    "orbit_altitude_m": 600_000.0 + swing * 40.0,
                    "orbit_phase_rad": 0.5 + swing * 0.02,
                    "payload_images_captured": 2.0 + swing * 1.0,
                }
            )
        )
    return steps


def _benign_slow_drift() -> list[ScenarioStep]:
    """A slow monotonic drift staying well inside every tolerance."""
    steps: list[ScenarioStep] = []
    for k in range(10):
        steps.append(
            ScenarioStep(
                measurements=_with(
                    battery_soc=0.90 - k * 0.004,
                    battery_energy_wh=900.0 - k * 4.0,
                    generation_w=120.0 - k * 1.0,
                    thermal_temperature_k=290.0 + k * 0.5,
                )
            )
        )
    return steps


def _benign_recovery_spike() -> list[ScenarioStep]:
    """A single in-tolerance spike that immediately recovers (must not persist)."""
    steps = _nominal_steps(4)
    steps.append(ScenarioStep(measurements=_with(generation_w=100.0)))  # ~1.3 sigma: benign
    steps.extend(_nominal_steps(3))
    return steps


_FALSE_POSITIVE_STREAMS: dict[str, list[ScenarioStep]] = {
    "benign_oscillation": _benign_oscillation(),
    "benign_slow_drift": _benign_slow_drift(),
    "benign_recovery_spike": _benign_recovery_spike(),
}


def run_false_positive_suite() -> dict[str, dict[str, object]]:
    """Run every benign stream and report anomalies/incidents (expect zeros).

    Returns a machine-readable mapping ``name -> {anomalies, incidents, metrics}``.
    A well-behaved deterministic pipeline yields zero physical anomalies and zero
    incidents on all three benign streams (Phase 3 §31).
    """
    report: dict[str, dict[str, object]] = {}
    for name, steps in _FALSE_POSITIVE_STREAMS.items():
        service = IntelligenceService(config=IntelligenceConfig(baseline_mode="static"))
        ground_truth = GroundTruth(faults=[], nominals=[NominalWindow(0.0, float(sum(s.dt_s for s in steps)))])
        run = service.run(_build_stream(steps), spacecraft_id=_SPACECRAFT, scenario=name, ground_truth=ground_truth)
        report[name] = {
            "anomalies": len(service.anomalies),
            "incidents": len(service.incidents),
            "correlations": len(service.correlations),
            "metrics": run.metrics.model_dump(mode="json"),
        }
    return report


__all__ = [
    "IntelScenarioRun",
    "ScenarioStep",
    "run_false_positive_suite",
    "run_intelligence_scenario",
    "scenario_names",
]
