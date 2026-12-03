"""Telemetry intelligence orchestration service (Phase 3 §3, §5–§25).

This is the single place that runs the deterministic pipeline end-to-end:

    record -> signals -> features/window -> detectors -> anomalies
           -> correlation -> incident formation -> prioritization -> events

Design guarantees
-----------------
- **Deterministic**: ``observed_at_s`` (a simulation-time anchor) is the only clock
  consulted. Wall-clock time is used *solely* for the optional ``duration_s``
  execution metadata, which is kept out of the deterministic result.
- **No execution authority**: the service emits intelligence events only. It never
  touches the Execution Gate and never mutates spacecraft state.
- **Replayable**: identical inputs + identical config ⇒ identical outputs, because
  there is no hidden randomness and no wall-clock dependence in the pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from app.domain.enums import (
    AnomalyClass,
    EventSeverity,
    EventSubsystem,
    EventType,
    EvidenceStrength,
    Severity,
    TelemetryQuality,
)
from app.domain.telemetry import TelemetryRecord
from app.intelligence.anomaly.engine import AnomalyEngine, DetectorConfig, derive_evidence
from app.intelligence.correlation.engine import CorrelationConfig, CorrelationEngine
from app.intelligence.evaluation import GroundTruth, evaluate
from app.intelligence.incidents.engine import IncidentConfig, IncidentFormer, IncidentUpdate
from app.intelligence.models import AnomalySignal, Correlation, DetectionMetrics, Incident, IntelligenceRun
from app.intelligence.prioritization.engine import PriorityEngine
from app.intelligence.signalizer import signalize_record
from app.intelligence.signals import features
from app.intelligence.signals.baseline import RollingBaseline, StaticBaseline
from app.intelligence.signals.window import FixedWindow, Window, WindowBuffer
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid

#: Severity -> event severity mapping (deterministic).
_EVENT_SEVERITY: dict[Severity, EventSeverity] = {
    Severity.LOW: EventSeverity.INFO,
    Severity.MEDIUM: EventSeverity.WARNING,
    Severity.HIGH: EventSeverity.ERROR,
    Severity.CRITICAL: EventSeverity.CRITICAL,
}
_EVIDENCE_RANK: dict[EvidenceStrength, int] = {
    EvidenceStrength.WEAK: 0,
    EvidenceStrength.MODERATE: 1,
    EvidenceStrength.STRONG: 2,
}


@dataclass(frozen=True)
class IntelligenceConfig:
    """The complete deterministic configuration of one intelligence service."""

    baseline_mode: str = "static"  # "static" or "rolling"
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    correlation: CorrelationConfig = field(default_factory=CorrelationConfig)
    incident: IncidentConfig = field(default_factory=IncidentConfig)
    window: Window = field(default_factory=lambda: FixedWindow(5))
    rolling_history: int = 20
    rolling_min_samples: int = 5

    def __post_init__(self) -> None:
        if self.baseline_mode not in ("static", "rolling"):
            raise ValueError("baseline_mode must be 'static' or 'rolling'")

    def as_dict(self) -> dict[str, object]:
        """Machine-readable configuration snapshot (for benchmark records)."""
        return {
            "baseline_mode": self.baseline_mode,
            "detector": self.detector.as_dict(),
            "correlation": self.correlation.as_dict(),
            "incident": self.incident.as_dict(),
            "window": self.window.describe(),
            "rolling_history": self.rolling_history,
            "rolling_min_samples": self.rolling_min_samples,
        }


@dataclass
class IntelligenceStep:
    """The deterministic outcome of processing one telemetry record."""

    signals: list = field(default_factory=list)
    anomalies: list[AnomalySignal] = field(default_factory=list)
    correlations: list[Correlation] = field(default_factory=list)
    incident_update: IncidentUpdate = field(default_factory=IncidentUpdate)


@dataclass
class IntelligenceService:
    """Runs the deterministic telemetry-intelligence pipeline for one spacecraft."""

    config: IntelligenceConfig = field(default_factory=IntelligenceConfig)
    bus: object | None = None
    new_id: object = None
    #: Optional persistence session. When supplied (and ``persist`` is true), the
    #: structured intelligence artifacts are written as rows in the same transaction
    #: as the emitted events, so a replay reconstructs identical state.
    session: object | None = None
    persist: bool = False

    # internal state (deterministic, per spacecraft)
    _buffers: dict[tuple[str, str], WindowBuffer] = field(default_factory=dict, repr=False)
    _baselines: dict[str, object] = field(default_factory=dict, repr=False)
    _anomalies: list[AnomalySignal] = field(default_factory=list, repr=False)
    _correlations: list[Correlation] = field(default_factory=list, repr=False)
    _incidents: list[Incident] = field(default_factory=list, repr=False)
    #: Front index of the rolling correlation window over ``_anomalies`` (monotonic time).
    _window_start: int = field(default=0, repr=False)
    #: Identities of already-emitted correlations, so a growing window never re-emits one.
    _correlation_identities: set[tuple] = field(default_factory=set, repr=False)

    def __post_init__(self) -> None:
        # The engines and signalizer contract for ``new_id`` is a zero-argument
        # callable that returns an id *string* (they call ``str(factory())``). We
        # therefore inject the bound ``_new_id`` (which resolves the injectable
        # factory and returns a string), never ``_id_factory`` — the latter returns
        # a callable, so passing it would stringify the function object itself
        # (F-OBS-1).
        self._anomaly_engine = AnomalyEngine(config=self.config.detector, new_id=self._new_id)
        self._correlation_engine = CorrelationEngine(config=self.config.correlation, new_id=self._new_id)
        self._incident_former = IncidentFormer(config=self.config.incident, new_id=self._new_id)
        self._priority_engine = PriorityEngine()
        self._repository = None
        if self.persist and self.session is not None:
            from app.intelligence.repository import IntelligenceRepository

            self._repository = IntelligenceRepository(self.session)

    # ------------------------------------------------------------------ #
    # Public accessors
    # ------------------------------------------------------------------ #
    @property
    def anomalies(self) -> list[AnomalySignal]:
        return list(self._anomalies)

    @property
    def correlations(self) -> list[Correlation]:
        return list(self._correlations)

    @property
    def incidents(self) -> list[Incident]:
        return list(self._incidents)

    @property
    def open_incidents(self) -> list[Incident]:
        return self._incident_former.open_incidents

    # ------------------------------------------------------------------ #
    # Core pipeline
    # ------------------------------------------------------------------ #
    def ingest(
        self,
        record: TelemetryRecord,
        *,
        observed_at_s: float,
        quality: TelemetryQuality = TelemetryQuality.VALID,
    ) -> IntelligenceStep:
        """Process one telemetry record through the full deterministic pipeline."""
        signals = signalize_record(record, observed_at_s=observed_at_s, quality=quality, new_id=self._new_id)
        step = IntelligenceStep(signals=signals)

        for signal in signals:
            anomaly = self._evaluate_signal(signal)
            if anomaly is not None:
                step.anomalies.append(anomaly)
                self._anomalies.append(anomaly)
                self._emit_anomaly(anomaly)

        # Correlate across the rolling correlation window (§12–13), not just this step,
        # so temporal kinds (REPEATED / ESCALATING / FOLLOWED_BY) are reachable. The
        # engine's own temporal clustering bounds the window, so this is deterministic.
        candidates = self._correlation_engine.correlate(self._recent_anomalies(observed_at_s))
        step.correlations = [c for c in candidates if self._record_correlation(c)]
        if step.correlations:
            self._correlations.extend(step.correlations)
            self._strengthen_evidence(step.anomalies, step.correlations)
            for correlation in step.correlations:
                self._emit_correlation(correlation)

        if step.anomalies:
            step.incident_update = self._incident_former.form(
                step.anomalies,
                step.correlations,
                timestamp=record.timestamp,
                now_s=observed_at_s,
            )
            self._prioritize(step.incident_update)
            self._track_incidents(step.incident_update)
            self._emit_incidents(step.incident_update)

        if self._repository is not None:
            self._repository.persist_step(
                anomalies=step.anomalies,
                correlations=step.correlations,
                incidents=step.incident_update.all_touched(),
                timestamp=record.timestamp,
            )

        return step

    def run(
        self,
        records: Iterable[tuple[TelemetryRecord, float, TelemetryQuality]],
        *,
        spacecraft_id: str = "SC-1",
        scenario: str = "",
        seed: int | None = None,
        ground_truth: GroundTruth | None = None,
        measure_duration: bool = False,
    ) -> IntelligenceRun:
        """Process a whole stream and return a machine-readable run record.

        ``records`` is an iterable of ``(record, observed_at_s, quality)``. The
        duration metadata is only measured when ``measure_duration`` is set, so the
        default path is fully deterministic.
        """
        started = None
        if measure_duration:
            import time

            started = time.monotonic()

        record_count = 0
        signal_count = 0
        for record, at_s, quality in records:
            step = self.ingest(record, observed_at_s=at_s, quality=quality)
            record_count += 1
            signal_count += len(step.signals)

        data_quality = sum(1 for a in self._anomalies if a.anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY)
        metrics = evaluate(self._anomalies, ground_truth) if ground_truth else DetectionMetrics()
        duration = None
        if started is not None:
            import time

            duration = round(time.monotonic() - started, 6)

        run = IntelligenceRun(
            run_id=self._new_id(),
            spacecraft_id=spacecraft_id,
            scenario=scenario,
            seed=seed,
            record_count=record_count,
            signal_count=signal_count,
            anomaly_count=len(self._anomalies),
            correlation_count=len(self._correlations),
            incident_count=len(self._incidents),
            data_quality_anomaly_count=data_quality,
            ground_truth_faults=[f.fault_type for f in (ground_truth.faults if ground_truth else [])],
            metrics=metrics,
            synthetic=True,
            timestamp=utc_now_iso(),
            deterministic=True,
            duration_s=duration,
        )
        if self._repository is not None:
            self._repository.record_run(run)
        return run

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _evaluate_signal(self, signal) -> AnomalySignal | None:
        # Failure-mode hardening (§18, §32): an untrusted (non-VALID) sample is a
        # data-quality problem. It is classified directly and is NEVER pushed into the
        # rolling window or run through physical detectors, so a bad reading can never
        # manufacture a physical anomaly or poison the features of later good samples.
        if signal.quality is not TelemetryQuality.VALID:
            return self._anomaly_engine.evaluate(signal, features.FeatureSet(count=1))

        key = (signal.spacecraft_id, signal.metric)
        buffer = self._buffers.get(key)
        if buffer is None:
            buffer = WindowBuffer(window=self.config.window)
            self._buffers[key] = buffer
        buffer.push(signal.value, signal.observed_at_s)

        values = buffer.samples()
        times = _times_for(buffer, signal.observed_at_s)
        baseline = self._baseline_for(signal.metric)
        window = self.config.window
        rolling_window = window.size if isinstance(window, FixedWindow) else max(1, len(values))
        fs = features.extract(values, times, rolling_window=rolling_window, baseline=_expected(baseline, signal.metric))

        # Update rolling baseline *after* features are extracted from the window, so
        # the expectation never includes the sample currently under test.
        if isinstance(baseline, RollingBaseline):
            baseline.observe(signal.metric, signal.value)

        return self._anomaly_engine.evaluate(
            signal,
            fs,
            window_values=values,
            window_times=times,
            baseline=baseline,
        )

    def _baseline_for(self, metric: str) -> object | None:
        if self.config.baseline_mode == "static":
            if metric not in self._baselines:
                self._baselines[metric] = StaticBaseline()
            return self._baselines[metric]
        baseline = self._baselines.get(metric)
        if baseline is None:
            baseline = RollingBaseline(
                history=self.config.rolling_history,
                min_samples=self.config.rolling_min_samples,
            )
            self._baselines[metric] = baseline
        return baseline

    def _recent_anomalies(self, at_s: float) -> list[AnomalySignal]:
        """Anomalies inside the rolling correlation window ending at ``at_s`` (§13).

        ``_anomalies`` is appended in non-decreasing time order, so the window is a
        contiguous tail; the front index advances lazily to keep this O(1) amortized.
        """
        cutoff = at_s - self.config.correlation.window_s
        while self._window_start < len(self._anomalies) and self._anomalies[self._window_start].observed_at_s < cutoff:
            self._window_start += 1
        return self._anomalies[self._window_start:]

    def _record_correlation(self, correlation: Correlation) -> bool:
        """Register a correlation identity; return False when it was already emitted."""
        identity = (
            correlation.kind.value,
            tuple(sorted(correlation.metrics)),
            tuple(sorted(s.value for s in correlation.subsystems)),
        )
        if identity in self._correlation_identities:
            return False
        self._correlation_identities.add(identity)
        return True

    def _strengthen_evidence(self, anomalies: list[AnomalySignal], correlations: list[Correlation]) -> None:
        """Upgrade anomaly evidence when a correlation spans multiple subsystems (§11)."""
        anomaly_by_id = {a.anomaly_id: a for a in anomalies}
        for correlation in correlations:
            distinct = len({s for s in correlation.subsystems})
            if distinct < 2:
                continue
            corroboration = distinct - 1
            for anomaly_id in correlation.anomaly_ids:
                anomaly = anomaly_by_id.get(anomaly_id)
                if anomaly is None:
                    continue
                upgraded = derive_evidence(
                    detector_count=anomaly.detector_count,
                    sample_count=anomaly.sample_count,
                    persistence_count=anomaly.persistence_count,
                    subsystem_corroboration=corroboration,
                    deviation_sigma=anomaly.deviation_sigma,
                )
                if _EVIDENCE_RANK[upgraded] > _EVIDENCE_RANK[anomaly.evidence]:
                    anomaly.evidence = upgraded

    def _prioritize(self, update: IncidentUpdate) -> None:
        for incident in update.all_touched():
            incident.priority = self._priority_engine.score(
                severity=incident.severity,
                evidence=incident.evidence,
                metric=incident.primary_metric,
                affected_subsystem_count=len(incident.affected_subsystems),
                correlation_count=len(incident.correlation_ids),
                persistence_count=1,
            )

    def _track_incidents(self, update: IncidentUpdate) -> None:
        known = {i.incident_id for i in self._incidents}
        for incident in update.all_touched():
            if incident.incident_id in known:
                index = next(
                    i for i, existing in enumerate(self._incidents) if existing.incident_id == incident.incident_id
                )
                self._incidents[index] = incident
            else:
                self._incidents.append(incident)

    # --- events ------------------------------------------------------- #
    def _emit_anomaly(self, anomaly: AnomalySignal) -> None:
        if self.bus is None:
            return
        event_type = (
            EventType.DATA_QUALITY_ALERT
            if anomaly.anomaly_class is AnomalyClass.DATA_QUALITY_ANOMALY
            else EventType.ANOMALY_DETECTED
        )
        self.bus.emit(
            event_type,
            subsystem=EventSubsystem.INTELLIGENCE,
            component="anomaly",
            severity=_EVENT_SEVERITY[anomaly.severity],
            payload={
                "anomaly_id": anomaly.anomaly_id,
                "spacecraft_id": anomaly.spacecraft_id,
                "subsystem": anomaly.subsystem.value,
                "metric": anomaly.metric,
                "detector": anomaly.detector.value,
                "anomaly_class": anomaly.anomaly_class.value,
                "severity": anomaly.severity.value,
                "evidence": anomaly.evidence.value,
                "observed_at_s": anomaly.observed_at_s,
                "explanation": anomaly.explanation,
            },
        )

    def _emit_correlation(self, correlation: Correlation) -> None:
        if self.bus is None:
            return
        self.bus.emit(
            EventType.CORRELATION_DETECTED,
            subsystem=EventSubsystem.INTELLIGENCE,
            component="correlation",
            severity=_EVENT_SEVERITY[correlation.severity],
            payload={
                "correlation_id": correlation.correlation_id,
                "spacecraft_id": correlation.spacecraft_id,
                "kind": correlation.kind.value,
                "anomaly_ids": correlation.anomaly_ids,
                "subsystems": [s.value for s in correlation.subsystems],
                "metrics": correlation.metrics,
                "time_span_s": correlation.time_span_s,
                "rationale": correlation.rationale,
            },
        )

    def _emit_incidents(self, update: IncidentUpdate) -> None:
        if self.bus is None:
            return
        for incident in update.opened:
            self._emit_incident(EventType.INCIDENT_OPENED, incident)
        for incident in update.escalated:
            self._emit_incident(EventType.INCIDENT_ESCALATED, incident)
        for incident in update.updated:
            self._emit_incident(EventType.INCIDENT_UPDATED, incident)
        for incident in update.resolved:
            self._emit_incident(EventType.INCIDENT_RESOLVED, incident)

    def _emit_incident(self, event_type: EventType, incident: Incident) -> None:
        self.bus.emit(
            event_type,
            subsystem=EventSubsystem.INTELLIGENCE,
            component="incident",
            severity=_EVENT_SEVERITY[incident.severity],
            payload={
                "incident_id": incident.incident_id,
                "spacecraft_id": incident.spacecraft_id,
                "status": incident.status.value,
                "severity": incident.severity.value,
                "primary_subsystem": incident.primary_subsystem.value,
                "primary_metric": incident.primary_metric,
                "priority": incident.priority.level.value,
                "score": incident.priority.score,
                "affected_subsystems": [s.value for s in incident.affected_subsystems],
                "update_count": incident.update_count,
                "escalation_reasons": incident.escalation_reasons,
                "last_update_s": incident.last_update_s,
            },
        )

    # --- ids ---------------------------------------------------------- #
    def _id_factory(self):
        factory = self.new_id
        if callable(factory):
            return factory
        return new_ulid

    def _new_id(self) -> str:
        return str(self._id_factory()())


def _expected(baseline: object | None, metric: str) -> float | None:
    if baseline is None:
        return None
    expected = getattr(baseline, "expected", lambda _m: None)(metric)
    return expected


def _times_for(buffer: WindowBuffer, at_s: float) -> list[float]:
    """Reconstruct the deterministic time axis for the buffered window samples.

    The window buffer stores values in order; the time axis is reconstructed as the
    most recent ``len(samples)`` anchors ending at ``at_s``. Because every sample in
    a run is pushed with a monotonically non-decreasing anchor, this yields a
    reproducible axis without storing per-sample timestamps alongside the window.
    """
    return list(buffer._times[-len(buffer.samples()):]) if buffer._times else [at_s]


__all__ = ["IntelligenceConfig", "IntelligenceService", "IntelligenceStep"]
