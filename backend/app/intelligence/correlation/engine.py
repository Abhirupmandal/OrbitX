"""The deterministic correlation engine (Phase 3 §12–§13).

Algorithm (documented, reproducible, no randomness):

1. Group anomalies by spacecraft and sort by ``(observed_at_s, anomaly_id)``.
2. Cluster by temporal chaining: a cluster ends when the gap between consecutive
   anomalies exceeds ``window_s`` (simulation seconds). Clustering is therefore
   independent of wall-clock time and identical under replay.
3. Classify each cluster:

   - same ``(subsystem, metric)`` recurring and its deviation magnitude
     non-decreasing across occurrences  -> ``ESCALATING``
   - same ``(subsystem, metric)`` recurring  -> ``REPEATED``
   - >= 2 distinct metrics within ``simultaneous_eps`` seconds -> ``SIMULTANEOUS``
   - >= 2 distinct metrics within ``near_s`` seconds -> ``NEAR_SIMULTANEOUS``
   - >= 2 distinct metrics otherwise -> ``FOLLOWED_BY``

Correlation severity is the maximum severity among its members. The engine only
ever emits *association*; ``rationale`` records the exact rule that fired.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.enums import CorrelationKind, Severity
from app.intelligence.models import AnomalySignal, Correlation

_SEVERITY_RANK: dict[Severity, int] = {
    Severity.LOW: 0,
    Severity.MEDIUM: 1,
    Severity.HIGH: 2,
    Severity.CRITICAL: 3,
}


@dataclass(frozen=True)
class CorrelationConfig:
    """Deterministic correlation configuration (seconds are simulation-time)."""

    window_s: float = 30.0
    near_s: float = 5.0
    simultaneous_eps: float = 1e-9
    min_members: int = 2

    def as_dict(self) -> dict[str, float]:
        return {
            "window_s": self.window_s,
            "near_s": self.near_s,
            "simultaneous_eps": self.simultaneous_eps,
            "min_members": self.min_members,
        }


@dataclass
class CorrelationEngine:
    """Groups anomaly signals into deterministic associations."""

    config: CorrelationConfig = field(default_factory=CorrelationConfig)
    new_id: object = None

    def correlate(self, anomalies: list[AnomalySignal]) -> list[Correlation]:
        """Return the deterministic list of correlations across ``anomalies``."""
        correlations: list[Correlation] = []
        for spacecraft_id, group in _by_spacecraft(anomalies).items():
            for cluster in self._clusters(group):
                if len(cluster) < self.config.min_members:
                    continue
                correlations.extend(self._classify(spacecraft_id, cluster))
        return correlations

    def _clusters(self, anomalies: list[AnomalySignal]) -> list[list[AnomalySignal]]:
        """Chain anomalies into temporal clusters (gap > window_s breaks a cluster)."""
        ordered = sorted(anomalies, key=lambda a: (a.observed_at_s, a.anomaly_id))
        clusters: list[list[AnomalySignal]] = []
        current: list[AnomalySignal] = []
        for anomaly in ordered:
            if current and anomaly.observed_at_s - current[-1].observed_at_s > self.config.window_s:
                clusters.append(current)
                current = []
            current.append(anomaly)
        if current:
            clusters.append(current)
        return clusters

    def _classify(self, spacecraft_id: str, cluster: list[AnomalySignal]) -> list[Correlation]:
        """Classify one cluster into one or more correlations (deterministic)."""
        by_metric: dict[tuple[str, str], list[AnomalySignal]] = {}
        for anomaly in cluster:
            by_metric.setdefault((anomaly.subsystem.value, anomaly.metric), []).append(anomaly)

        results: list[Correlation] = []

        # Repeated / escalating patterns: one (subsystem, metric) seen >= 2 times.
        for members in by_metric.values():
            if len(members) < self.config.min_members:
                continue
            ordered = sorted(members, key=lambda a: (a.observed_at_s, a.anomaly_id))
            magnitudes = [abs(a.deviation) if a.deviation is not None else 0.0 for a in ordered]
            escalating = all(magnitudes[i] >= magnitudes[i - 1] for i in range(1, len(magnitudes))) and any(
                magnitudes[i] > magnitudes[i - 1] for i in range(1, len(magnitudes))
            )
            kind = CorrelationKind.ESCALATING if escalating else CorrelationKind.REPEATED
            rationale = (
                "same metric recurs with non-decreasing deviation magnitude"
                if escalating
                else "same metric recurs within the correlation window"
            )
            results.append(self._build(spacecraft_id, kind, ordered, rationale))

        # Multi-metric relationships: >= 2 distinct metrics in the cluster.
        if len(by_metric) >= self.config.min_members:
            span = _span(cluster)
            if span <= self.config.simultaneous_eps:
                kind, rationale = CorrelationKind.SIMULTANEOUS, "distinct metrics observed at the same sim-time"
            elif span <= self.config.near_s:
                kind, rationale = (
                    CorrelationKind.NEAR_SIMULTANEOUS,
                    f"distinct metrics within {self.config.near_s}s of each other",
                )
            else:
                kind, rationale = (
                    CorrelationKind.FOLLOWED_BY,
                    f"distinct metrics within {self.config.window_s}s (one follows another)",
                )
            # Only emit once per distinct-metric set (all members of the cluster).
            results.append(self._build(spacecraft_id, kind, sorted(cluster, key=lambda a: a.observed_at_s), rationale))

        return results

    def _build(
        self,
        spacecraft_id: str,
        kind: CorrelationKind,
        members: list[AnomalySignal],
        rationale: str,
    ) -> Correlation:
        return Correlation(
            correlation_id=self._next_id(),
            spacecraft_id=spacecraft_id,
            kind=kind,
            anomaly_ids=[a.anomaly_id for a in members],
            subsystems=_unique([a.subsystem for a in members]),
            metrics=_unique([a.metric for a in members]),
            time_span_s=_span(members),
            severity=max((a.severity for a in members), key=lambda s: _SEVERITY_RANK[s]),
            window_s=self.config.window_s,
            rationale=rationale,
        )

    def _next_id(self) -> str:
        factory = self.new_id
        if callable(factory):
            return str(factory())
        from app.platform.ids import new_ulid

        return new_ulid()


def _by_spacecraft(anomalies: list[AnomalySignal]) -> dict[str, list[AnomalySignal]]:
    grouped: dict[str, list[AnomalySignal]] = {}
    for anomaly in anomalies:
        grouped.setdefault(anomaly.spacecraft_id, []).append(anomaly)
    return grouped


def _span(members: list[AnomalySignal]) -> float:
    if len(members) < 2:
        return 0.0
    times = [a.observed_at_s for a in members]
    return round(max(times) - min(times), 12)


def _unique(values: list[object]) -> list:
    seen: list = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


__all__ = ["CorrelationConfig", "CorrelationEngine"]
