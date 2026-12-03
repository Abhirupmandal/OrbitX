"""Anomaly detection (Phase 3 §9–§11).

Deterministic detectors that answer *"is this behaviour unusual?"* — never
*"what caused it?"*. The subpackage exposes:

- :mod:`app.intelligence.anomaly.detectors` — the four documented detectors
  (threshold, z-score, rate-of-change, persistence) as pure functions.
- :mod:`app.intelligence.anomaly.engine` — the anomaly engine that runs the
  detectors over a signal window, merges corroborating detectors into a single
  :class:`~app.intelligence.models.AnomalySignal`, and derives evidence.
"""

from app.intelligence.anomaly import detectors, engine

__all__ = ["detectors", "engine"]
