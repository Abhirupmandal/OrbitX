"""Deterministic baseline models (Phase 3 §8).

A *baseline* answers "what did we expect this signal to be?". Two deterministic
mechanisms are provided and never mixed ambiguously:

- :class:`StaticBaseline` — a named, documented expectation per metric (an
  engineering nominal value and an engineering tolerance). This is synthetic
  configuration for the research twin, **not** flight data.
- :class:`RollingBaseline` — an expectation *learned deterministically* from the
  most recent ``history`` samples of a metric (mean) with a spread estimate
  (population standard deviation). No learning algorithm, no LLM, no trained
  model: it is the arithmetic mean/stdev of a bounded history window.

Both baselines expose the same ``expected`` / ``sigma`` / ``available`` surface so
detectors (§9) are agnostic to which baseline is configured. ``sigma`` is a
*scale*, never a probability: detectors treat ``|observed - expected| / sigma`` as
a reproducible deviation measure, not as a p-value.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.intelligence.signals import features

#: Stabilising decimal precision (mirrors features.ROUND_DP).
ROUND_DP = features.ROUND_DP

#: Default number of most-recent samples a rolling baseline learns from.
DEFAULT_ROLLING_HISTORY = 20


def _round(value: float) -> float:
    return round(value, ROUND_DP)


@dataclass(frozen=True)
class BaselineValue:
    """A static expectation for one metric: nominal value and engineering scale."""

    expected: float
    sigma: float

    def __post_init__(self) -> None:
        if self.sigma <= 0.0:
            raise ValueError("BaselineValue.sigma must be > 0 (a deviation scale)")


#: Canonical static expectations (synthetic engineering nominals + tolerances).
#: Values mirror the deterministic scenario nominal; ``sigma`` is an engineering
#: deviation scale chosen so a genuine fault drives several sigma of excursion.
STATIC_NOMINAL: dict[str, BaselineValue] = {
    "orbit_altitude_m": BaselineValue(600_000.0, 5_000.0),
    "orbit_phase_rad": BaselineValue(0.5, 0.25),
    "battery_soc": BaselineValue(0.90, 0.05),
    "battery_energy_wh": BaselineValue(900.0, 50.0),
    "generation_w": BaselineValue(120.0, 15.0),
    "consumption_w": BaselineValue(30.0, 10.0),
    "thermal_temperature_k": BaselineValue(290.0, 8.0),
    "comms_latency_s": BaselineValue(0.2, 0.05),
    "payload_images_captured": BaselineValue(2.0, 1.0),
}


@dataclass
class StaticBaseline:
    """A fixed, documented expectation per metric (parameterised for tests)."""

    values: dict[str, BaselineValue] = field(default_factory=lambda: dict(STATIC_NOMINAL))

    def available(self, metric: str) -> bool:
        """Whether a static expectation exists for ``metric``."""
        return metric in self.values

    def expected(self, metric: str) -> float | None:
        """The nominal value for ``metric``, or ``None`` when unknown."""
        value = self.values.get(metric)
        return value.expected if value else None

    def sigma(self, metric: str) -> float | None:
        """The engineering deviation scale for ``metric``, or ``None``."""
        value = self.values.get(metric)
        return value.sigma if value else None

    def as_dict(self) -> dict[str, dict[str, float]]:
        """Machine-readable snapshot of the static baseline."""
        return {m: {"expected": v.expected, "sigma": v.sigma} for m, v in sorted(self.values.items())}


@dataclass
class RollingBaseline:
    """A deterministic expectation learned from recent samples (mean/stdev).

    The baseline stores at most ``history`` most-recent samples per metric; it is
    order-preserving and consults no wall-clock time. ``expected`` is the mean of
    the stored history; ``sigma`` is its population standard deviation. Until
    ``min_samples`` have been observed the baseline is *not available* and the
    detector must fall back (or abstain) rather than invent an expectation.
    """

    history: int = DEFAULT_ROLLING_HISTORY
    min_samples: int = 5
    _values: dict[str, list[float]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if self.history < 1:
            raise ValueError("RollingBaseline.history must be >= 1")
        if self.min_samples < 2:
            raise ValueError("RollingBaseline.min_samples must be >= 2")

    def observe(self, metric: str, value: float) -> None:
        """Record a new sample for ``metric`` (bounded, order-preserving)."""
        series = self._values.setdefault(metric, [])
        series.append(float(value))
        if len(series) > self.history:
            # Keep only the most recent ``history`` samples.
            del series[: len(series) - self.history]

    def observe_many(self, samples: dict[str, float]) -> None:
        """Record one sample for each metric in ``samples``."""
        for metric, value in samples.items():
            self.observe(metric, value)

    def count(self, metric: str) -> int:
        """Number of samples currently stored for ``metric``."""
        return len(self._values.get(metric, []))

    def available(self, metric: str) -> bool:
        """Whether enough samples exist to form an expectation for ``metric``."""
        return self.count(metric) >= self.min_samples

    def expected(self, metric: str) -> float | None:
        """Mean of the stored history for ``metric`` (``None`` if unavailable)."""
        if not self.available(metric):
            return None
        return features.mean(self._values[metric])

    def sigma(self, metric: str) -> float | None:
        """Population stdev of the history for ``metric``.

        Returns ``None`` when unavailable. A perfectly flat history yields a
        ``sigma`` of ``0.0`` (a zero spread is meaningful and is preserved, not
        replaced by a fabricated value).
        """
        if not self.available(metric):
            return None
        return features.stdev(self._values[metric])

    def as_dict(self) -> dict[str, dict[str, object]]:
        """Machine-readable snapshot of the rolling baseline."""
        return {
            metric: {
                "count": len(values),
                "expected": features.mean(values),
                "sigma": features.stdev(values),
                "available": len(values) >= self.min_samples,
            }
            for metric, values in sorted(self._values.items())
        }


#: A baseline provider is either concrete mechanism (detectors depend on the surface).
Baseline = StaticBaseline | RollingBaseline


def deviation(value: float, expected: float, sigma: float) -> tuple[float, float | None]:
    """Return ``(absolute_deviation, signed_sigma)`` for a value vs a baseline.

    ``signed_sigma`` is ``(value - expected) / sigma`` and is ``None`` when
    ``sigma`` is not a usable positive scale (a zero-variance baseline).
    """
    absolute = _round(value - expected)
    if sigma is None or not math.isfinite(sigma) or sigma <= 0.0:
        return absolute, None
    return absolute, _round((value - expected) / sigma)


__all__ = [
    "STATIC_NOMINAL",
    "Baseline",
    "BaselineValue",
    "RollingBaseline",
    "StaticBaseline",
    "deviation",
]
