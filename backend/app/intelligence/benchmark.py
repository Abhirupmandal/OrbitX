"""Research benchmark record builder (Phase 3 §23, §28, §35).

A benchmark record is the reproducible research artefact. It keeps the
*deterministic* part (inputs, configuration, detections, ground truth, metrics)
completely separate from the *wall-clock* ``execution`` metadata, so the record can
be diffed and reproduced on any machine. Wall-clock timing is never an input to the
pipeline and never affects a detection.
"""
from __future__ import annotations

from app.intelligence.models import BenchmarkRecord, IntelligenceRun
from app.intelligence.service import IntelligenceConfig, IntelligenceService
from app.platform.ids import new_ulid


def build_benchmark_record(
    *,
    scenario: str,
    service: IntelligenceService,
    run: IntelligenceRun,
    initial_state: dict[str, object] | None = None,
    injected_faults: list[str] | None = None,
    record_count: int | None = None,
) -> BenchmarkRecord:
    """Assemble a deterministic :class:`BenchmarkRecord` from a completed run."""
    execution: dict[str, object] = {
        # Wall-clock metadata only — explicitly not part of the deterministic result.
        "duration_s": run.duration_s,
        "measured": run.duration_s is not None,
    }
    return BenchmarkRecord(
        experiment_id=new_ulid(),
        scenario=scenario,
        seed=run.seed,
        spacecraft_id=run.spacecraft_id,
        initial_state=initial_state or {},
        record_count=record_count if record_count is not None else run.record_count,
        injected_faults=injected_faults or run.ground_truth_faults,
        detected_anomalies=[a.metric for a in service.anomalies],
        incidents=[i.incident_id for i in service.incidents],
        ground_truth=run.ground_truth_faults,
        metrics=run.metrics,
        detector_config=_detector_config(service.config),
        config=service.config.as_dict(),
        execution=execution,
        synthetic=True,
    )


def _detector_config(config: IntelligenceConfig) -> dict[str, object]:
    return {"baseline_mode": config.baseline_mode, **config.detector.as_dict()}


__all__ = ["build_benchmark_record"]
