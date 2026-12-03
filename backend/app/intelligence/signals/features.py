"""Deterministic time-series feature extraction (Phase 3 §6).

Every feature has an explicit mathematical definition and is reproducible. The
functions are pure: given the same numeric sequence they return the same result
on any machine. IEEE-754 artifacts are rounded to a stable precision where a
feature is compared against a threshold.

Definitions
-----------
mean(x)   = (1/n) * sum(x_i)
median(x) = middle value of the sorted sequence (mean of the two middles if even)
stdev(x)  = sqrt( (1/n) * sum((x_i - mean)^2) )      (population variance)
range(x)  = max(x) - min(x)
delta(x)  = x_n - x_1                                 (last minus first)
rate(x)   = delta(x) / (t_n - t_1)                    (per second, needs times)
slope(x)  = least-squares slope of x against t          (per second)
ema(x,a)  = x_1, then ema_i = a*x_i + (1-a)*ema_{i-1}
variance(x) = stdev(x)**2
persistence_duration(x) = t_n - t_1
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

#: Stable decimal precision for features compared against thresholds.
ROUND_DP = 12


def _round(value: float) -> float:
    return round(value, ROUND_DP)


def mean(values: list[float]) -> float | None:
    """Arithmetic mean, or ``None`` for an empty sequence."""
    if not values:
        return None
    return _round(math.fsum(values) / len(values))


def minimum(values: list[float]) -> float | None:
    """Smallest value, or ``None`` for an empty sequence."""
    return min(values) if values else None


def maximum(values: list[float]) -> float | None:
    """Largest value, or ``None`` for an empty sequence."""
    return max(values) if values else None


def median(values: list[float]) -> float | None:
    """Median value, or ``None`` for an empty sequence."""
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return _round((ordered[mid - 1] + ordered[mid]) / 2.0)


def stdev(values: list[float]) -> float | None:
    """Population standard deviation, or ``None`` for an empty sequence."""
    if not values:
        return None
    m = math.fsum(values) / len(values)
    variance = math.fsum((v - m) ** 2 for v in values) / len(values)
    return _round(math.sqrt(variance))


def variance(values: list[float]) -> float | None:
    """Population variance, or ``None`` for an empty sequence."""
    if not values:
        return None
    m = math.fsum(values) / len(values)
    return _round(math.fsum((v - m) ** 2 for v in values) / len(values))


def value_range(values: list[float]) -> float | None:
    """Max minus min, or ``None`` for an empty sequence."""
    if not values:
        return None
    return _round(max(values) - min(values))


def delta(values: list[float]) -> float:
    """Difference between the last and first value (0.0 for < 2 samples)."""
    if len(values) < 2:
        return 0.0
    return _round(values[-1] - values[0])


def rate(values: list[float], times: list[float]) -> float | None:
    """Rate of change per second (last-first)/(t_last-t_first).

    Returns ``None`` when fewer than two samples exist or the time span is zero
    (a single-instant frame has no defined rate).
    """
    if len(values) < 2 or len(times) < 2:
        return None
    span = times[-1] - times[0]
    if abs(span) < 1e-12:
        return None
    return _round((values[-1] - values[0]) / span)


def slope(values: list[float], times: list[float]) -> float | None:
    """Least-squares slope of ``values`` against ``times`` (per second).

    ``None`` when fewer than two samples exist or the time axis has no spread.
    """
    n = min(len(values), len(times))
    if n < 2:
        return None
    t_mean = math.fsum(times[:n]) / n
    v_mean = math.fsum(values[:n]) / n
    denom = math.fsum((t - t_mean) ** 2 for t in times[:n])
    if abs(denom) < 1e-12:
        return None
    numer = math.fsum((times[i] - t_mean) * (values[i] - v_mean) for i in range(n))
    return _round(numer / denom)


def ema(values: list[float], alpha: float = 0.5) -> float | None:
    """Exponential moving average; ``None`` for an empty sequence."""
    if not values:
        return None
    if not 0.0 < alpha <= 1.0:
        raise ValueError("ema alpha must be in (0, 1]")
    acc = values[0]
    for value in values[1:]:
        acc = alpha * value + (1.0 - alpha) * acc
    return _round(acc)


def rolling_mean(values: list[float], window: int) -> float | None:
    """Mean of the last ``window`` values (``None`` if insufficient samples)."""
    if window < 1:
        raise ValueError("rolling window must be >= 1")
    if len(values) < window:
        return None
    return mean(values[-window:])


def rolling_stdev(values: list[float], window: int) -> float | None:
    """Population stdev of the last ``window`` values (``None`` if insufficient)."""
    if window < 1:
        raise ValueError("rolling window must be >= 1")
    if len(values) < window:
        return None
    return stdev(values[-window:])


def deviation_from_baseline(value: float, baseline: float) -> float:
    """Observed value minus the baseline expectation."""
    return _round(value - baseline)


def persistence_duration(times: list[float]) -> float:
    """Elapsed simulated seconds between the first and last sample."""
    if len(times) < 2:
        return 0.0
    return _round(times[-1] - times[0])


@dataclass
class FeatureSet:
    """A deterministic bundle of computed features for one signal series."""

    count: int = 0
    current: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    mean: float | None = None
    median: float | None = None
    stdev: float | None = None
    variance: float | None = None
    value_range: float | None = None
    delta: float = 0.0
    rate: float | None = None
    slope: float | None = None
    ema: float | None = None
    rolling_mean: float | None = None
    rolling_stdev: float | None = None
    baseline_deviation: float | None = None
    persistence_duration_s: float = 0.0
    samples: list[float] = field(default_factory=list, repr=False)

    def as_dict(self) -> dict[str, object]:
        """Return the features as a JSON-friendly mapping (excludes raw samples)."""
        return {
            "count": self.count,
            "current": self.current,
            "min": self.minimum,
            "max": self.maximum,
            "mean": self.mean,
            "median": self.median,
            "stdev": self.stdev,
            "variance": self.variance,
            "range": self.value_range,
            "delta": self.delta,
            "rate": self.rate,
            "slope": self.slope,
            "ema": self.ema,
            "rolling_mean": self.rolling_mean,
            "rolling_stdev": self.rolling_stdev,
            "baseline_deviation": self.baseline_deviation,
            "persistence_duration_s": self.persistence_duration_s,
        }


def extract(
    values: list[float],
    times: list[float] | None = None,
    *,
    rolling_window: int = 3,
    alpha: float = 0.5,
    baseline: float | None = None,
) -> FeatureSet:
    """Compute the full deterministic :class:`FeatureSet` for a series.

    ``baseline`` (when supplied) adds the deviation-from-baseline feature.
    """
    times = times or []
    fs = FeatureSet(
        count=len(values),
        current=values[-1] if values else None,
        minimum=minimum(values),
        maximum=maximum(values),
        mean=mean(values),
        median=median(values),
        stdev=stdev(values),
        variance=variance(values),
        value_range=value_range(values),
        delta=delta(values),
        rate=rate(values, times),
        slope=slope(values, times),
        ema=ema(values, alpha),
        rolling_mean=rolling_mean(values, rolling_window),
        rolling_stdev=rolling_stdev(values, rolling_window),
        persistence_duration_s=persistence_duration(times),
        samples=list(values),
    )
    if baseline is not None and fs.current is not None:
        fs.baseline_deviation = deviation_from_baseline(fs.current, baseline)
    return fs


__all__ = [
    "FeatureSet",
    "delta",
    "deviation_from_baseline",
    "ema",
    "extract",
    "maximum",
    "mean",
    "median",
    "minimum",
    "persistence_duration",
    "rate",
    "rolling_mean",
    "rolling_stdev",
    "slope",
    "stdev",
    "value_range",
    "variance",
]
