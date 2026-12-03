"""The four deterministic anomaly detectors (Phase 3 §9).

Each detector is a pure function of a :class:`DetectorContext` returning a
:class:`DetectorResult`. No detector mutates state, consults wall-clock time,
uses randomness, or calls an LLM. Every rule has an explicit, documented
definition so a detection can always be explained and reproduced.

Detectors implemented
---------------------
THRESHOLD       observed value crosses a documented engineering warning/critical
                bound for the metric (direction-aware).
ZSCORE          |observed - expected| / sigma >= ``zscore_threshold`` where
                ``expected``/``sigma`` come from the configured baseline.
RATE_OF_CHANGE  |rate| over the current window exceeds ``rate_factor`` times the
                metric's documented engineering rate envelope.
PERSISTENCE     the last ``persistence_min_count`` samples *all* lie beyond the
                baseline band ``persistence_sigma_band`` (a sustained condition,
                not one noisy reading).

Severity is derived from reproducible magnitudes only; evidence/confidence is
computed separately in :mod:`engine` (§11). A detector never asserts a root cause.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.domain.enums import DetectorKind, Severity
from app.intelligence.models import Signal
from app.intelligence.signals import features, schema

#: Deterministic z (sigma) band -> severity mapping (documented, reproducible).
SEVERITY_SIGMA_BANDS: tuple[tuple[float, Severity], ...] = (
    (6.0, Severity.CRITICAL),
    (4.5, Severity.HIGH),
    (3.0, Severity.MEDIUM),
)
SEVERITY_SIGMA_FLOOR = Severity.LOW


@dataclass(frozen=True)
class ThresholdSpec:
    """A documented engineering threshold for one metric."""

    metric: str
    direction: str  # "above" or "below"
    warning: float
    critical: float


#: Engineering thresholds for the research twin (synthetic, NOT flight limits).
THRESHOLD_SPECS: dict[str, ThresholdSpec] = {
    "battery_soc": ThresholdSpec("battery_soc", "below", 0.30, 0.15),
    "battery_energy_wh": ThresholdSpec("battery_energy_wh", "below", 300.0, 150.0),
    "generation_w": ThresholdSpec("generation_w", "below", 60.0, 20.0),
    "consumption_w": ThresholdSpec("consumption_w", "above", 200.0, 400.0),
    "thermal_temperature_k": ThresholdSpec("thermal_temperature_k", "above", 320.0, 330.0),
    "comms_latency_s": ThresholdSpec("comms_latency_s", "above", 1.0, 5.0),
    "orbit_altitude_m": ThresholdSpec("orbit_altitude_m", "below", 200_000.0, 100_000.0),
}


@dataclass
class DetectorContext:
    """Everything a detector needs — all deterministic inputs, no ambient state."""

    signal: Signal
    features: features.FeatureSet
    window_values: list[float] = field(default_factory=list)
    window_times: list[float] = field(default_factory=list)
    #: Baseline provider: StaticBaseline or RollingBaseline (see signals.baseline).
    baseline: object | None = None


@dataclass
class DetectorResult:
    """The outcome of one detector for one signal."""

    detector: DetectorKind
    fired: bool
    severity: Severity = Severity.LOW
    observed: float | None = None
    expected: float | None = None
    deviation: float | None = None
    deviation_sigma: float | None = None
    explanation: str = ""
    metadata: dict[str, object] = field(default_factory=dict)


def severity_from_sigma(sigma: float | None) -> Severity:
    """Map a signed sigma excursion magnitude to a documented severity band."""
    if sigma is None or not math.isfinite(sigma):
        return SEVERITY_SIGMA_FLOOR
    magnitude = abs(sigma)
    for threshold, severity in SEVERITY_SIGMA_BANDS:
        if magnitude >= threshold:
            return severity
    return SEVERITY_SIGMA_FLOOR


def _baseline_tuple(context: DetectorContext) -> tuple[float | None, float | None]:
    """Resolve ``(expected, sigma)`` from the configured baseline, if any."""
    baseline = context.baseline
    metric = context.signal.metric
    if baseline is None:
        return None, None
    available = getattr(baseline, "available", None)
    if callable(available) and not available(metric):
        return None, None
    expected = getattr(baseline, "expected", lambda _m: None)(metric)
    sigma = getattr(baseline, "sigma", lambda _m: None)(metric)
    return expected, sigma


# --------------------------------------------------------------------------- #
# Detectors
# --------------------------------------------------------------------------- #
def detect_threshold(context: DetectorContext) -> DetectorResult:
    """Fire when the observed value crosses a documented engineering bound."""
    metric = context.signal.metric
    spec = THRESHOLD_SPECS.get(metric)
    if spec is None or context.features.current is None:
        return DetectorResult(DetectorKind.THRESHOLD, fired=False, explanation="no threshold defined")

    observed = context.features.current
    if spec.direction == "below":
        if observed <= spec.critical:
            severity = Severity.CRITICAL
        elif observed <= spec.warning:
            severity = Severity.MEDIUM
        else:
            return DetectorResult(DetectorKind.THRESHOLD, fired=False, observed=observed, explanation="within bound")
    else:
        if observed >= spec.critical:
            severity = Severity.CRITICAL
        elif observed >= spec.warning:
            severity = Severity.MEDIUM
        else:
            return DetectorResult(DetectorKind.THRESHOLD, fired=False, observed=observed, explanation="within bound")

    bound = spec.critical if severity is Severity.CRITICAL else spec.warning
    return DetectorResult(
        DetectorKind.THRESHOLD,
        fired=True,
        severity=severity,
        observed=observed,
        expected=bound,
        deviation=round(observed - bound, features.ROUND_DP),
        explanation=f"{metric}={observed} breached {spec.direction} {severity.value.lower()} bound {bound}",
        metadata={"direction": spec.direction, "bound": bound, "warning": spec.warning, "critical": spec.critical},
    )


def detect_zscore(context: DetectorContext, *, threshold: float = 3.0) -> DetectorResult:
    """Fire when the value deviates from the baseline by >= ``threshold`` sigma."""
    observed = context.features.current
    expected, sigma = _baseline_tuple(context)
    if observed is None or expected is None:
        return DetectorResult(DetectorKind.ZSCORE, fired=False, explanation="baseline unavailable")
    if sigma is None or not math.isfinite(sigma) or sigma <= 0.0:
        return DetectorResult(
            DetectorKind.ZSCORE,
            fired=False,
            observed=observed,
            expected=expected,
            explanation="zero-variance baseline (no sigma scale)",
        )
    z = (observed - expected) / sigma
    if abs(z) < threshold:
        return DetectorResult(
            DetectorKind.ZSCORE,
            fired=False,
            observed=observed,
            expected=expected,
            deviation=round(observed - expected, features.ROUND_DP),
            deviation_sigma=round(z, features.ROUND_DP),
            explanation=f"|z|={abs(z):.3f} < {threshold}",
        )
    return DetectorResult(
        DetectorKind.ZSCORE,
        fired=True,
        severity=severity_from_sigma(z),
        observed=observed,
        expected=expected,
        deviation=round(observed - expected, features.ROUND_DP),
        deviation_sigma=round(z, features.ROUND_DP),
        explanation=f"|z|={abs(z):.3f} >= {threshold} vs expected {expected}",
        metadata={"threshold": threshold},
    )


def detect_rate_of_change(context: DetectorContext, *, factor: float = 3.0) -> DetectorResult:
    """Fire when the window rate exceeds ``factor`` × the engineering envelope."""
    metric = context.signal.metric
    spec = schema.spec_for(metric)
    window_rate = context.features.rate
    if spec is None or window_rate is None:
        return DetectorResult(DetectorKind.RATE_OF_CHANGE, fired=False, explanation="rate undefined")
    envelope = spec.expected_max_rate * factor
    if abs(window_rate) <= envelope:
        return DetectorResult(
            DetectorKind.RATE_OF_CHANGE,
            fired=False,
            observed=window_rate,
            expected=spec.expected_max_rate,
            explanation=f"|rate|={abs(window_rate):.4f} <= {envelope}",
        )
    # Severity scales with how far past the envelope the rate is.
    ratio = abs(window_rate) / spec.expected_max_rate
    severity = severity_from_sigma(ratio)
    return DetectorResult(
        DetectorKind.RATE_OF_CHANGE,
        fired=True,
        severity=severity,
        observed=window_rate,
        expected=spec.expected_max_rate,
        deviation=round(window_rate, features.ROUND_DP),
        explanation=f"|rate|={abs(window_rate):.4f} > {factor}x envelope {spec.expected_max_rate}",
        metadata={"envelope": envelope, "factor": factor, "ratio": round(ratio, features.ROUND_DP)},
    )


def detect_persistence(
    context: DetectorContext,
    *,
    min_count: int = 3,
    band_sigma: float = 2.0,
    min_duration_s: float = 0.0,
) -> DetectorResult:
    """Fire when the last ``min_count`` samples all lie beyond ``band_sigma``.

    A single noisy reading can cross a band; a *persistent* condition cannot.
    Uses the stored window so the rule is over the recent series, not a single point.
    """
    expected, sigma = _baseline_tuple(context)
    values = context.window_values
    if expected is None or sigma is None or sigma <= 0.0 or len(values) < min_count:
        return DetectorResult(DetectorKind.PERSISTENCE, fired=False, explanation="insufficient data for persistence")
    band = band_sigma * sigma
    recent = values[-min_count:]
    breaches = [v for v in recent if abs(v - expected) >= band]
    duration = features.persistence_duration(context.window_times[-min_count:]) if context.window_times else 0.0
    if len(breaches) < min_count or duration < min_duration_s:
        return DetectorResult(
            DetectorKind.PERSISTENCE,
            fired=False,
            expected=expected,
            explanation=f"{len(breaches)}/{min_count} samples beyond {band_sigma}sigma band",
        )
    worst = max(recent, key=lambda v: abs(v - expected))
    worst_sigma = (worst - expected) / sigma
    return DetectorResult(
        DetectorKind.PERSISTENCE,
        fired=True,
        severity=severity_from_sigma(worst_sigma),
        observed=worst,
        expected=expected,
        deviation=round(worst - expected, features.ROUND_DP),
        deviation_sigma=round(worst_sigma, features.ROUND_DP),
        explanation=f"{min_count} consecutive samples beyond {band_sigma}sigma band for {duration:.1f}s",
        metadata={"min_count": min_count, "band_sigma": band_sigma, "duration_s": duration},
    )


#: Registry mapping each detector kind to its (context, config) -> result callable.
DETECTORS: dict[DetectorKind, object] = {
    DetectorKind.THRESHOLD: detect_threshold,
    DetectorKind.ZSCORE: detect_zscore,
    DetectorKind.RATE_OF_CHANGE: detect_rate_of_change,
    DetectorKind.PERSISTENCE: detect_persistence,
}


__all__ = [
    "DETECTORS",
    "SEVERITY_SIGMA_BANDS",
    "THRESHOLD_SPECS",
    "DetectorContext",
    "DetectorResult",
    "ThresholdSpec",
    "detect_persistence",
    "detect_rate_of_change",
    "detect_threshold",
    "detect_zscore",
    "severity_from_sigma",
]
