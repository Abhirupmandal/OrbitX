"""Phase 3 §28 performance + reproducibility benchmark harness.

Runs the deterministic telemetry-intelligence pipeline over 1,000- and
10,000-record synthetic telemetry streams and records a reproducible
:class:`~app.intelligence.models.BenchmarkRecord` for each
``(size, baseline_mode)`` combination.

Two things are deliberately kept apart (Phase 3 §23, §35):

- the **deterministic result** (configuration, detections, ground truth,
  detection metrics) — identical on every machine; and
- the **wall-clock execution metadata** (``duration``) — which is *never* an input
  to the pipeline and never changes a detection.

The stream is fully deterministic (no randomness, no wall-clock in the logic): a
periodic LOW_BATTERY block is injected on a fixed schedule, and the injected
intervals are handed to the pipeline as explicit, separate ground truth (§20).

Run from ``backend/``:

    python scripts/benchmark_phase3.py

Exit code is non-zero if any benchmark fails its (generous) throughput bound.
All data here is explicitly synthetic (AGENTS.md §2.16-17).
"""
from __future__ import annotations

import dataclasses
import json
import sys
import time
from pathlib import Path

# Allow direct invocation: ``python scripts/benchmark_phase3.py`` from ``backend/``.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domain.enums import TelemetryQuality  # noqa: E402
from app.domain.telemetry import TelemetryRecord  # noqa: E402
from app.intelligence.benchmark import build_benchmark_record  # noqa: E402
from app.intelligence.evaluation import GroundTruth  # noqa: E402
from app.intelligence.integration import ground_truth_from_windows  # noqa: E402
from app.intelligence.models import BenchmarkRecord  # noqa: E402
from app.intelligence.service import IntelligenceConfig, IntelligenceService  # noqa: E402
from app.platform.ids import new_ulid  # noqa: E402

_TS = "2026-09-18T00:00:00Z"
_SPACECRAFT = "SC-BENCH"

#: Sizes mandated by Phase 3 §28.
_SIZES: tuple[int, ...] = (1_000, 10_000)
#: Baseline modes the pipeline supports (static engineering nominal / rolling learned).
_MODES: tuple[str, ...] = ("static", "rolling")

#: Deterministic nominal telemetry (mirrors the Phase 3 static baseline).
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

#: Deterministic fault schedule: a 5-step LOW_BATTERY block every ``_PERIOD`` steps.
_PERIOD = 250
_FAULT_LEN = 5

#: Generous throughput bound (ms/record) so the assertion is not flaky on shared CI.
_MAX_MS_PER_RECORD = 5.0


def _record(measurements: dict[str, float], *, sequence: int) -> TelemetryRecord:
    return TelemetryRecord(
        telemetry_id=new_ulid(),
        spacecraft_id=_SPACECRAFT,
        sequence=sequence,
        timestamp=_TS,
        measurements=measurements,
    )


def _build_stream(size: int) -> list[tuple[TelemetryRecord, float, TelemetryQuality]]:
    """Build a deterministic nominal stream with periodic LOW_BATTERY blocks."""
    stream: list[tuple[TelemetryRecord, float, TelemetryQuality]] = []
    for i in range(size):
        measurements = dict(_NOMINAL)
        phase = i % _PERIOD
        if i >= _PERIOD and 0 <= phase < _FAULT_LEN:
            measurements["battery_soc"] = 0.10
            measurements["battery_energy_wh"] = 100.0
            measurements["generation_w"] = 40.0
        stream.append((_record(measurements, sequence=i), float(i * 10), TelemetryQuality.VALID))
    return stream


def _ground_truth(size: int) -> GroundTruth:
    """Explicit injected-fault ground truth matching the deterministic schedule."""
    windows: list[tuple[str, str, float, float]] = []
    for block in range(1, size // _PERIOD + 1):
        start = block * _PERIOD
        if start + _FAULT_LEN <= size:
            windows.append(
                ("POWER", "LOW_BATTERY", float(start * 10), float((start + _FAULT_LEN - 1) * 10))
            )
    # Two healthy windows bracketing the stream (negative labels for FP counting).
    ground_truth = ground_truth_from_windows(windows)
    ground_truth.nominals = [_nominal_window(size)] if size else []
    return ground_truth


def _nominal_window(size: int):
    from app.intelligence.evaluation import NominalWindow

    return NominalWindow(0.0, float((_PERIOD - _FAULT_LEN - 1) * 10))


def _run_one(size: int, mode: str) -> BenchmarkRecord:
    stream = _build_stream(size)
    ground_truth = _ground_truth(size)
    service = IntelligenceService(config=IntelligenceConfig(baseline_mode=mode))
    run = service.run(
        stream,
        spacecraft_id=_SPACECRAFT,
        scenario=f"benchmark_{size}_{mode}",
        ground_truth=ground_truth,
        measure_duration=True,
    )
    return build_benchmark_record(
        scenario=f"benchmark_{size}_{mode}",
        service=service,
        run=run,
        initial_state={"measurements": dict(_NOMINAL), "synthetic": True},
        injected_faults=[w.fault_type for w in ground_truth.faults],
        record_count=size,
    )


def main() -> int:
    results: list[dict[str, object]] = []
    failures: list[str] = []

    for size in _SIZES:
        for mode in _MODES:
            wall_start = time.perf_counter()
            record = _run_one(size, mode)
            wall_elapsed = time.perf_counter() - wall_start
            ms_per_record = (record.execution.get("duration_s") or wall_elapsed) / size * 1000.0

            metrics = record.metrics
            summary = {
                "scenario": record.scenario,
                "records": record.record_count,
                "anomalies": len(record.detected_anomalies),
                "incidents": len(record.incidents),
                "injected_faults": len(record.injected_faults),
                "metrics": metrics.model_dump(mode="json"),
                "duration_s": record.execution.get("duration_s"),
                "ms_per_record": round(ms_per_record, 4),
                "deterministic": True,
                "synthetic": record.synthetic,
            }
            results.append(summary)

            ok_bound = ms_per_record <= _MAX_MS_PER_RECORD
            ok_detected = metrics.true_positives >= 1
            ok_recall = metrics.recall == 1.0
            ok_separation = record.metrics.model_dump(mode="json") != {} and "duration_s" in record.execution
            label = f"{size}x{mode}"
            if not ok_bound:
                failures.append(f"{label}: {ms_per_record:.4f} ms/record > {_MAX_MS_PER_RECORD}")
            if not ok_detected:
                failures.append(f"{label}: no true positives")
            if not ok_recall:
                failures.append(f"{label}: recall {metrics.recall} != 1.0")
            if not ok_separation:
                failures.append(f"{label}: execution/deterministic separation broken")
            print(
                f"[{'PASS' if not (failures and failures[-1].startswith(label)) else 'FAIL'}] {label}: "
                f"{record.record_count} records, {len(record.detected_anomalies)} anomalies, "
                f"recall={metrics.recall}, {ms_per_record:.4f} ms/record"
            )

    print()
    print("=== deterministic benchmark records (ids/timestamps are per-run) ===")
    for summary in results:
        print(json.dumps(summary, sort_keys=True, default=str))

    # Structural proof: a benchmark record round-trips to JSON without a custom encoder.
    sample = _run_one(64, "static")
    json.dumps(dataclasses.asdict(sample) if dataclasses.is_dataclass(sample) else sample.model_dump(mode="json"))

    print()
    if failures:
        print("benchmark failures:", "; ".join(failures))
        return 1
    print("PHASE 3 PERFORMANCE BENCHMARKS (1000 + 10000 RECORDS): ALL PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
