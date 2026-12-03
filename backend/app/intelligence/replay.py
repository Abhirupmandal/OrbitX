"""Deterministic intelligence replay (Phase 3 §24).

Replay re-runs a recorded telemetry stream through a *fresh* intelligence service
and returns the exact detections that stream produces. Because the pipeline never
consults wall-clock time and never mutates spacecraft state, identical
``(stream, config)`` inputs always yield an identical detection signature — which
is what makes an ORBIT-X experiment reproducible (AGENTS.md §2.9, Phase 3 §35).

Replay is a **read/analysis** operation: it does not ingest into the live twin and
does not touch the Execution Gate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from app.domain.enums import TelemetryQuality
from app.domain.telemetry import TelemetryRecord
from app.intelligence.evaluation import GroundTruth
from app.intelligence.models import AnomalySignal, Correlation, Incident, IntelligenceRun
from app.intelligence.service import IntelligenceConfig, IntelligenceService

__all__ = ["ReplayResult", "is_reproducible", "replay", "replay_signature"]

#: A stream is an ordered sequence of ``(record, observed_at_s, quality)``.
Stream = Iterable[tuple[TelemetryRecord, float, TelemetryQuality]]


@dataclass
class ReplayResult:
    """The deterministic outcome of replaying one telemetry stream."""

    run: IntelligenceRun
    anomalies: list[AnomalySignal] = field(default_factory=list)
    correlations: list[Correlation] = field(default_factory=list)
    incidents: list[Incident] = field(default_factory=list)


def replay(
    stream: Stream,
    *,
    config: IntelligenceConfig | None = None,
    spacecraft_id: str = "SC-1",
    scenario: str = "",
    seed: int | None = None,
    ground_truth: GroundTruth | None = None,
    new_id: object = None,
) -> ReplayResult:
    """Replay ``stream`` through a fresh, deterministic intelligence service.

    No wall-clock duration is measured, so two replays of the same stream are
    byte-for-byte comparable (modulo generated ids).
    """
    service = IntelligenceService(config=config or IntelligenceConfig(), new_id=new_id)
    run = service.run(
        stream,
        spacecraft_id=spacecraft_id,
        scenario=scenario,
        seed=seed,
        ground_truth=ground_truth,
        measure_duration=False,
    )
    return ReplayResult(
        run=run,
        anomalies=service.anomalies,
        correlations=service.correlations,
        incidents=service.incidents,
    )


def replay_signature(result: ReplayResult) -> tuple:
    """Return a stable, id-free signature of the detections in a replay.

    Ids are ULIDs generated per run, so they are deliberately excluded: the
    signature captures *what was detected* (metric, subsystem, detector, severity,
    evidence, time anchor) rather than *which instance* was detected.
    """
    anomalies = tuple(
        sorted(
            (a.metric, a.subsystem.value, a.detector.value, a.severity.value, a.evidence.value, a.observed_at_s)
            for a in result.anomalies
        )
    )
    correlations = tuple(
        sorted((c.kind.value, tuple(sorted(c.metrics)), round(c.time_span_s, 6)) for c in result.correlations)
    )
    incidents = tuple(
        sorted(
            (i.primary_subsystem.value, i.primary_metric, i.severity.value, i.priority.level.value)
            for i in result.incidents
        )
    )
    return (anomalies, correlations, incidents)


def is_reproducible(first: ReplayResult, second: ReplayResult) -> bool:
    """Return True when two replays produced identical detection signatures."""
    return replay_signature(first) == replay_signature(second)
