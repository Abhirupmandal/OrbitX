"""Explicit temporal windows (Phase 3 §7).

Windows are explicit and deterministic. Two kinds exist and are **never mixed**
silently:

- :class:`FixedWindow`   — the last ``size`` samples (sample-based).
- :class:`RollingWindow` — samples within the last ``span`` seconds of
  simulation time (time-based).

Both slice/keep temporal order and never consult wall-clock time. A time-based
window uses the signal's ``observed_at_s`` (a deterministic simulation-time
anchor), so live and replayed runs produce identical windows.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FixedWindow:
    """A sample-count window: the most recent ``size`` samples."""

    size: int = 5

    def __post_init__(self) -> None:
        if self.size < 1:
            raise ValueError("FixedWindow.size must be >= 1")

    def limit(self) -> int:
        return self.size

    def describe(self) -> dict[str, object]:
        return {"kind": "fixed", "size": self.size}


@dataclass(frozen=True)
class RollingWindow:
    """A time-span window: samples within ``span_s`` seconds of the latest."""

    span_s: float = 60.0
    max_samples: int = 1000

    def __post_init__(self) -> None:
        if self.span_s <= 0.0:
            raise ValueError("RollingWindow.span_s must be > 0")
        if self.max_samples < 1:
            raise ValueError("RollingWindow.max_samples must be >= 1")

    def limit(self) -> int:
        return self.max_samples

    def describe(self) -> dict[str, object]:
        return {"kind": "rolling", "span_s": self.span_s, "max_samples": self.max_samples}


Window = FixedWindow | RollingWindow


@dataclass
class WindowBuffer:
    """A deterministic, ordered sliding buffer of numeric samples.

    Timestamps (simulation-time anchors) are stored alongside values so both
    window kinds can be applied to the *same* buffer without ambiguity.
    """

    window: Window = field(default_factory=lambda: FixedWindow(5))
    _values: list[float] = field(default_factory=list, repr=False)
    _times: list[float] = field(default_factory=list, repr=False)

    def push(self, value: float, at_s: float) -> None:
        """Append a sample (order-preserving)."""
        self._values.append(float(value))
        self._times.append(float(at_s))

    def samples(self) -> list[float]:
        """Return the values currently inside the window (temporal order)."""
        if isinstance(self.window, FixedWindow):
            if self.window.size >= len(self._values):
                return list(self._values)
            return list(self._values[-self.window.size :])
        # RollingWindow: keep samples whose sim-time anchor is within the span of
        # the newest sample. Deterministic because times are simulation anchors.
        if not self._values:
            return []
        newest = self._times[-1]
        kept = [
            value
            for value, at_s in zip(self._values, self._times, strict=True)
            if newest - at_s <= self.window.span_s + 1e-9
        ]
        if len(kept) > self.window.max_samples:
            kept = kept[-self.window.max_samples :]
        return kept

    def __len__(self) -> int:
        return len(self.samples())


__all__ = ["FixedWindow", "RollingWindow", "Window", "WindowBuffer"]
