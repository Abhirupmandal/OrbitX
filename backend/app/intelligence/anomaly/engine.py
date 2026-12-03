"""The deterministic anomaly engine (Phase 3 §9–§11, §18).

The engine runs every configured detector over one signal window and *fuses* the
results into a single :class:`~app.intelligence.models.AnomalySignal`:

- Detector fusion is deterministic: the anomaly severity is the maximum severity
  of the detectors that fired, and the reported expectation/deviation is taken
  from the highest-severity (ties broken by a fixed detector priority) detector.
- Evidence strength (§11) is derived only from reproducible quantities: how many
  independent detectors agreed, how many corroborating samples exist, and whether
  the deviation is sustained (persistence). It is never an arbitrary AI confidence.
- Data quality (§18): a signal whose telemetry verdict is not ``VALID`` produces a
  ``DATA_QUALITY_ANOMALY`` and is *never* reported as a physical spacecraft
  anomaly. Physical detectors are not run over an untrusted sample.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.enums import (
    AnomalyClass,
    DetectorKind,
    EvidenceStrength,
    Severity,
    TelemetryQuality,
)
from app.intelligence.anomaly import detectors
from app.intelligence.models import AnomalySignal, Signal
from app.intelligence.signals import features, schema

#: Severity ordering for deterministic reduction (higher index == more severe).
_SEVERITY_ORDER: dict[Severity, int] = {
    Severity.LOW: 0,
    Severity.MEDIUM: 1,
    Severity.HIGH: 2,
    Severity.CRITICAL: 3,
}

#: Fixed tie-break priority when two detectors report the same severity.
_DETECTOR_PRIORITY: dict[DetectorKind, int] = {
    DetectorKind.THRESHOLD: 0,
    DetectorKind.ZSCORE: 1,
    DetectorKind.RATE_OF_CHANGE: 2,
    DetectorKind.PERSISTENCE: 3,
}


@dataclass
class DetectorConfig:
    """Deterministic detector configuration (all thresholds explicit)."""

    zscore_threshold: float = 3.0
    rate_factor: float = 3.0
    persistence_min_count: int = 3
    persistence_band_sigma: float = 2.0
    persistence_min_duration_s: float = 0.0
    enabled: tuple[DetectorKind, ...] = (
        DetectorKind.THRESHOLD,
        DetectorKind.ZSCORE,
        DetectorKind.RATE_OF_CHANGE,
        DetectorKind.PERSISTENCE,
    )

    def as_dict(self) -> dict[str, object]:
        """Machine-readable configuration snapshot (for benchmark records)."""
        return {
            "zscore_threshold": self.zscore_threshold,
            "rate_factor": self.rate_factor,
            "persistence_min_count": self.persistence_min_count,
            "persistence_band_sigma": self.persistence_band_sigma,
            "persistence_min_duration_s": self.persistence_min_duration_s,
            "enabled": [k.value for k in self.enabled],
        }


@dataclass
class AnomalyEngine:
    """Runs the documented detectors and fuses them into anomaly signals."""

    config: DetectorConfig = field(default_factory=DetectorConfig)
    new_id: object = None  # injectable id factory (defaults to ULID in service)

    def evaluate(
        self,
        signal: Signal,
        fs: features.FeatureSet,
        *,
        window_values: list[float] | None = None,
        window_times: list[float] | None = None,
        baseline: object | None = None,
        subsystem_corroboration: int = 0,
    ) -> AnomalySignal | None:
        """Evaluate one signal; return an anomaly, or ``None`` when nominal.

        ``subsystem_corroboration`` is the number of *other* subsystems with a
        related anomaly in the same temporal neighbourhood (supplied by the
        correlation stage). It strengthens evidence but never changes severity.
        """
        if signal.quality is not TelemetryQuality.VALID:
            return self._data_quality_anomaly(signal, subsystem_corroboration=subsystem_corroboration)

        context = detectors.DetectorContext(
            signal=signal,
            features=fs,
            window_values=list(window_values or fs.samples),
            window_times=list(window_times or []),
            baseline=baseline,
        )
        fired = self._run_detectors(context)
        if not fired:
            return None

        chosen = self._choose(fired)
        severity = chosen.severity
        evidence = derive_evidence(
            detector_count=len(fired),
            sample_count=max(1, fs.count),
            persistence_count=(self.config.persistence_min_count if DetectorKind.PERSISTENCE in
                               {r.detector for r in fired} else 1),
            subsystem_corroboration=subsystem_corroboration,
            deviation_sigma=chosen.deviation_sigma,
        )
        return AnomalySignal(
            anomaly_id=self._next_id(),
            spacecraft_id=signal.spacecraft_id,
            subsystem=signal.subsystem,
            metric=signal.metric,
            detector=chosen.detector,
            anomaly_class=AnomalyClass.PHYSICAL_ANOMALY,
            timestamp=signal.timestamp,
            observed_at_s=signal.observed_at_s,
            observed=chosen.observed,
            expected=chosen.expected,
            deviation=chosen.deviation,
            deviation_sigma=chosen.deviation_sigma,
            severity=severity,
            evidence=evidence,
            sample_count=max(1, fs.count),
            detector_count=len(fired),
            persistence_count=(
                self.config.persistence_min_count
                if DetectorKind.PERSISTENCE in {r.detector for r in fired}
                else 1
            ),
            persistence_duration_s=fs.persistence_duration_s,
            source_telemetry_ids=[signal.telemetry_id] if signal.telemetry_id else [],
            explanation=chosen.explanation,
            metadata={
                "detectors": [r.detector.value for r in fired],
                "baseline": _baseline_kind(baseline),
                "criticality": schema.criticality_for(signal.metric),
            },
        )

    def _run_detectors(self, context: detectors.DetectorContext) -> list[detectors.DetectorResult]:
        """Run enabled detectors and return only those that fired (deterministic order)."""
        results: list[detectors.DetectorResult] = []
        for kind in self.config.enabled:
            if kind is DetectorKind.THRESHOLD:
                result = detectors.detect_threshold(context)
            elif kind is DetectorKind.ZSCORE:
                result = detectors.detect_zscore(context, threshold=self.config.zscore_threshold)
            elif kind is DetectorKind.RATE_OF_CHANGE:
                result = detectors.detect_rate_of_change(context, factor=self.config.rate_factor)
            elif kind is DetectorKind.PERSISTENCE:
                result = detectors.detect_persistence(
                    context,
                    min_count=self.config.persistence_min_count,
                    band_sigma=self.config.persistence_band_sigma,
                    min_duration_s=self.config.persistence_min_duration_s,
                )
            else:  # pragma: no cover - guarded by enum membership
                continue
            if result.fired:
                results.append(result)
        return results

    @staticmethod
    def _choose(fired: list[detectors.DetectorResult]) -> detectors.DetectorResult:
        """Pick the representative result: max severity, fixed detector tie-break."""
        return max(fired, key=lambda r: (_SEVERITY_ORDER[r.severity], -_DETECTOR_PRIORITY[r.detector]))

    def _data_quality_anomaly(self, signal: Signal, *, subsystem_corroboration: int) -> AnomalySignal:
        """Build a DATA_QUALITY_ANOMALY for a non-VALID telemetry sample."""
        severity = Severity.MEDIUM
        if signal.quality in (TelemetryQuality.INVALID, TelemetryQuality.OUT_OF_RANGE):
            severity = Severity.HIGH
        evidence = EvidenceStrength.MODERATE if subsystem_corroboration else EvidenceStrength.WEAK
        return AnomalySignal(
            anomaly_id=self._next_id(),
            spacecraft_id=signal.spacecraft_id,
            subsystem=signal.subsystem,
            metric=signal.metric,
            detector=DetectorKind.THRESHOLD,
            anomaly_class=AnomalyClass.DATA_QUALITY_ANOMALY,
            timestamp=signal.timestamp,
            observed_at_s=signal.observed_at_s,
            observed=signal.value,
            expected=None,
            deviation=None,
            deviation_sigma=None,
            severity=severity,
            evidence=evidence,
            sample_count=1,
            detector_count=1,
            persistence_count=1,
            source_telemetry_ids=[signal.telemetry_id] if signal.telemetry_id else [],
            explanation=f"telemetry quality {signal.quality.value} for {signal.metric}",
            metadata={"quality": signal.quality.value, "criticality": schema.criticality_for(signal.metric)},
        )

    def _next_id(self) -> str:
        factory = self.new_id
        if callable(factory):
            return str(factory())
        from app.platform.ids import new_ulid

        return new_ulid()


def derive_evidence(
    *,
    detector_count: int,
    sample_count: int,
    persistence_count: int,
    subsystem_corroboration: int = 0,
    deviation_sigma: float | None = None,
) -> EvidenceStrength:
    """Derive deterministic evidence strength from reproducible quantities (§11).

    Rules (documented, deterministic):

    - STRONG   when >= 2 independent detectors agree, **or** a sustained pattern
      (>= 3 corroborating samples / persistence) is combined with any corroboration.
    - MODERATE when a single detector fires on a well-sampled window (>= 3 samples)
      or a strong deviation is present (>= 3 sigma), or another subsystem corroborates.
    - WEAK     otherwise (a single detector on a thin window with no corroboration).

    Evidence strength never inflates severity: severity is governed by magnitude.
    """
    strong_sigma = deviation_sigma is not None and abs(deviation_sigma) >= 3.0
    corroborated = subsystem_corroboration > 0
    sustained = persistence_count >= 3 or sample_count >= 5

    if detector_count >= 2 or (sustained and (corroborated or persistence_count >= 3)):
        return EvidenceStrength.STRONG
    if sample_count >= 3 or strong_sigma or corroborated or persistence_count >= 3:
        return EvidenceStrength.MODERATE
    return EvidenceStrength.WEAK


def _baseline_kind(baseline: object | None) -> str:
    if baseline is None:
        return "none"
    name = type(baseline).__name__
    return "static" if "Static" in name else "rolling" if "Rolling" in name else name


__all__ = ["AnomalyEngine", "DetectorConfig", "derive_evidence"]
