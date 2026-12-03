"""Deterministic incident formation, deduplication and escalation (Phase 3 §14–§16).

Lifecycle
---------
OPEN -> INVESTIGATING -> CONTAINED -> RESOLVED

Transitions here are deterministic and driven only by observed evidence or an
explicit external call. An incident never "resolves itself" by asserting a fault
was fixed; ``RESOLVED`` only closes the *intelligence* object (Phase 3 §14).

Deduplication (§15)
-------------------
Anomalies that share a ``correlation_key`` (``spacecraft:subsystem:metric``)
attach to the same OPEN incident. ``anomaly_ids`` is a de-duplicated, ordered set,
so a burst of identical readings yields one incident, not N.

Escalation (§16)
----------------
An existing incident is escalated exactly when a deterministic condition holds:
severity increases, a new subsystem becomes affected, or evidence strengthens.
Every reason is appended to ``escalation_reasons`` (never overwritten).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.enums import EvidenceStrength, IncidentStatus, Severity, SubsystemName
from app.intelligence.models import AnomalySignal, Correlation, Incident

_SEVERITY_RANK: dict[Severity, int] = {
    Severity.LOW: 0,
    Severity.MEDIUM: 1,
    Severity.HIGH: 2,
    Severity.CRITICAL: 3,
}
_EVIDENCE_RANK: dict[EvidenceStrength, int] = {
    EvidenceStrength.WEAK: 0,
    EvidenceStrength.MODERATE: 1,
    EvidenceStrength.STRONG: 2,
}


def correlation_key(subsystem: SubsystemName, metric: str) -> str:
    """The deterministic grouping key for an incident."""
    return f"{subsystem.value}:{metric}"


@dataclass(frozen=True)
class IncidentConfig:
    """Deterministic incident configuration (simulation-time durations)."""

    #: An open incident with no new supporting anomaly for this many sim-seconds
    #: is eligible for deterministic auto-resolution of the *intelligence* object.
    auto_resolve_after_s: float = 120.0
    consolidate: bool = True

    def as_dict(self) -> dict[str, object]:
        return {"auto_resolve_after_s": self.auto_resolve_after_s, "consolidate": self.consolidate}


@dataclass
class IncidentUpdate:
    """The deterministic outcome of one formation pass."""

    opened: list[Incident] = field(default_factory=list)
    updated: list[Incident] = field(default_factory=list)
    escalated: list[Incident] = field(default_factory=list)
    resolved: list[Incident] = field(default_factory=list)

    def all_touched(self) -> list[Incident]:
        return [*self.opened, *self.updated, *self.escalated, *self.resolved]


@dataclass
class IncidentFormer:
    """Forms and maintains incidents from anomalies and correlations."""

    config: IncidentConfig = field(default_factory=IncidentConfig)
    new_id: object = None
    _open: dict[str, Incident] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    @property
    def open_incidents(self) -> list[Incident]:
        """Snapshot of currently open (non-RESOLVED) incidents, deterministic order."""
        return [self._open[key] for key in sorted(self._open) if self._open[key].status is not IncidentStatus.RESOLVED]

    def form(
        self,
        anomalies: list[AnomalySignal],
        correlations: list[Correlation] | None = None,
        *,
        timestamp: str,
        now_s: float,
    ) -> IncidentUpdate:
        """Attach anomalies to incidents, opening/escalating as needed.

        Deterministic: anomalies are processed in ``(observed_at_s, anomaly_id)``
        order, so the same inputs always yield the same incidents.
        """
        correlations = correlations or []
        update = IncidentUpdate()
        correlated_by_anomaly = _correlation_index(correlations)

        for anomaly in sorted(anomalies, key=lambda a: (a.observed_at_s, a.anomaly_id)):
            key = correlation_key(anomaly.subsystem, anomaly.metric)
            incident = self._open.get(key)
            if incident is None or incident.status is IncidentStatus.RESOLVED:
                incident = self._open_new(key, anomaly, timestamp, now_s, correlated_by_anomaly)
                update.opened.append(incident)
                continue
            change = self._absorb(incident, anomaly, timestamp, now_s, correlated_by_anomaly)
            if change == "escalated":
                update.escalated.append(incident)
            elif change == "updated":
                update.updated.append(incident)

        update.resolved.extend(self._auto_resolve(timestamp=timestamp, now_s=now_s))
        return update

    def resolve(self, incident_id: str, *, reason: str, timestamp: str, now_s: float) -> Incident | None:
        """Explicitly resolve an incident on external evidence (§14)."""
        for incident in self._open.values():
            if incident.incident_id == incident_id and incident.status is not IncidentStatus.RESOLVED:
                incident.status = IncidentStatus.RESOLVED
                incident.resolution_reason = reason
                incident.last_update = timestamp
                incident.last_update_s = now_s
                return incident
        return None

    def set_status(self, incident_id: str, status: IncidentStatus, *, timestamp: str, now_s: float) -> Incident | None:
        """Explicitly move an incident through its lifecycle (deterministic operator action)."""
        for incident in self._open.values():
            if incident.incident_id == incident_id:
                incident.status = status
                incident.last_update = timestamp
                incident.last_update_s = now_s
                return incident
        return None

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _open_new(
        self,
        key: str,
        anomaly: AnomalySignal,
        timestamp: str,
        now_s: float,
        correlations: dict[str, list[str]],
    ) -> Incident:
        incident = Incident(
            incident_id=self._next_id(),
            spacecraft_id=anomaly.spacecraft_id,
            status=IncidentStatus.OPEN,
            severity=anomaly.severity,
            correlation_key=key,
            primary_subsystem=anomaly.subsystem,
            primary_metric=anomaly.metric,
            anomaly_class=anomaly.anomaly_class,
            start_time=timestamp,
            last_update=timestamp,
            start_s=anomaly.observed_at_s,
            last_update_s=max(now_s, anomaly.observed_at_s),
            affected_subsystems=[anomaly.subsystem],
            anomaly_ids=[anomaly.anomaly_id],
            correlation_ids=list(correlations.get(anomaly.anomaly_id, [])),
            evidence=anomaly.evidence,
            update_count=1,
        )
        self._open[key] = incident
        return incident

    def _absorb(
        self,
        incident: Incident,
        anomaly: AnomalySignal,
        timestamp: str,
        now_s: float,
        correlations: dict[str, list[str]],
    ) -> str:
        """Merge one anomaly into an existing incident. Returns ``opened``/``updated``/
        ``escalated`` — the deterministic classification of the merge."""
        reasons: list[str] = []
        if anomaly.anomaly_id not in incident.anomaly_ids:
            incident.anomaly_ids = [*incident.anomaly_ids, anomaly.anomaly_id]
        for cid in correlations.get(anomaly.anomaly_id, []):
            if cid not in incident.correlation_ids:
                incident.correlation_ids = [*incident.correlation_ids, cid]

        if _SEVERITY_RANK[anomaly.severity] > _SEVERITY_RANK[incident.severity]:
            reasons.append(f"severity increased {incident.severity.value}->{anomaly.severity.value}")
            incident.severity = anomaly.severity
        if anomaly.subsystem not in incident.affected_subsystems:
            reasons.append(f"new subsystem affected: {anomaly.subsystem.value}")
            incident.affected_subsystems = [*incident.affected_subsystems, anomaly.subsystem]
        if _EVIDENCE_RANK[anomaly.evidence] > _EVIDENCE_RANK[incident.evidence]:
            reasons.append(f"evidence strengthened {incident.evidence.value}->{anomaly.evidence.value}")
            incident.evidence = anomaly.evidence

        incident.update_count += 1
        incident.last_update = timestamp
        incident.last_update_s = max(now_s, anomaly.observed_at_s)
        if reasons:
            if incident.status is IncidentStatus.OPEN:
                incident.status = IncidentStatus.INVESTIGATING
            incident.escalation_reasons = [*incident.escalation_reasons, *reasons]
            return "escalated"
        return "updated"

    def _auto_resolve(self, *, timestamp: str, now_s: float) -> list[Incident]:
        """Deterministically close incidents with no recent supporting anomaly.

        Only the intelligence object is resolved; this never asserts a spacecraft
        fault was fixed (Phase 3 §14).
        """
        resolved: list[Incident] = []
        for incident in self._open.values():
            if incident.status is IncidentStatus.RESOLVED:
                continue
            idle = now_s - incident.last_update_s
            if idle >= self.config.auto_resolve_after_s:
                incident.status = IncidentStatus.RESOLVED
                incident.resolution_reason = (
                    f"no supporting anomaly for {self.config.auto_resolve_after_s}s (intelligence only)"
                )
                incident.last_update = timestamp
                incident.last_update_s = now_s
                resolved.append(incident)
        return resolved

    def _next_id(self) -> str:
        factory = self.new_id
        if callable(factory):
            return str(factory())
        from app.platform.ids import new_ulid

        return new_ulid()


def _correlation_index(correlations: list[Correlation]) -> dict[str, list[str]]:
    """Map anomaly_id -> correlation_ids that include it (deterministic order)."""
    index: dict[str, list[str]] = {}
    for correlation in correlations:
        for anomaly_id in correlation.anomaly_ids:
            index.setdefault(anomaly_id, []).append(correlation.correlation_id)
    return index


__all__ = ["IncidentConfig", "IncidentFormer", "IncidentUpdate", "correlation_key"]
