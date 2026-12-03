"""Intelligence persistence repository (Phase 3 §26).

Maps the typed intelligence contracts (``anomalies``, ``correlations``,
``incidents``, ``intelligence_runs``, ``intelligence_benchmarks``) to ORM rows.

Design guarantees
-----------------
- **Analysis-only**: this repository writes *intelligence about* observed telemetry.
  It never writes spacecraft state, never touches the Execution Gate, and confers
  no execution authority on any consumer.
- **Structural fidelity**: every queryable column is also mirrored inside the JSON
  ``payload`` so a row can be reconstructed into its full typed model without
  information loss.
- **Deterministic**: timestamps and ids come from the caller (the service), never
  from the database, so replaying a run reproduces identical rows.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.intelligence.models import (
    AnomalySignal,
    BenchmarkRecord,
    Correlation,
    Incident,
    IntelligenceRun,
)
from app.platform import orm

__all__ = ["IntelligenceRepository"]


class IntelligenceRepository:
    """Persist and query telemetry-intelligence artifacts for one session."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # --- writes ------------------------------------------------------- #
    def record_anomaly(self, anomaly: AnomalySignal) -> None:
        """Persist one anomaly (idempotent by ``anomaly_id``)."""
        self.session.merge(
            orm.AnomalyRow(
                anomaly_id=anomaly.anomaly_id,
                spacecraft_id=anomaly.spacecraft_id,
                subsystem=anomaly.subsystem.value,
                metric=anomaly.metric,
                detector=anomaly.detector.value,
                anomaly_class=anomaly.anomaly_class.value,
                severity=anomaly.severity.value,
                evidence=anomaly.evidence.value,
                observed_at_s=anomaly.observed_at_s,
                timestamp=anomaly.timestamp,
                payload=anomaly.model_dump(mode="json"),
            )
        )

    def record_correlation(self, correlation: Correlation, *, timestamp: str) -> None:
        """Persist one correlation. ``timestamp`` is supplied (deterministic)."""
        self.session.merge(
            orm.CorrelationRow(
                correlation_id=correlation.correlation_id,
                spacecraft_id=correlation.spacecraft_id,
                kind=correlation.kind.value,
                severity=correlation.severity.value,
                time_span_s=correlation.time_span_s,
                window_s=correlation.window_s,
                anomaly_ids=list(correlation.anomaly_ids),
                subsystems=[s.value for s in correlation.subsystems],
                metrics=list(correlation.metrics),
                timestamp=timestamp,
                payload=correlation.model_dump(mode="json"),
            )
        )

    def record_incident(self, incident: Incident) -> None:
        """Persist (upsert) one incident, reflecting its current lifecycle status."""
        self.session.merge(
            orm.IncidentRow(
                incident_id=incident.incident_id,
                spacecraft_id=incident.spacecraft_id,
                status=incident.status.value,
                severity=incident.severity.value,
                correlation_key=incident.correlation_key,
                primary_subsystem=incident.primary_subsystem.value,
                primary_metric=incident.primary_metric,
                anomaly_class=incident.anomaly_class.value,
                priority_level=incident.priority.level.value,
                priority_score=incident.priority.score,
                update_count=incident.update_count,
                start_s=incident.start_s,
                last_update_s=incident.last_update_s,
                start_time=incident.start_time,
                last_update=incident.last_update,
                payload=incident.model_dump(mode="json"),
            )
        )

    def record_run(self, run: IntelligenceRun) -> None:
        """Persist one intelligence run record."""
        self.session.merge(
            orm.IntelligenceRunRow(
                run_id=run.run_id,
                spacecraft_id=run.spacecraft_id,
                scenario=run.scenario,
                seed=run.seed,
                record_count=run.record_count,
                anomaly_count=run.anomaly_count,
                correlation_count=run.correlation_count,
                incident_count=run.incident_count,
                ground_truth_faults=list(run.ground_truth_faults),
                metrics=run.metrics.model_dump(mode="json"),
                synthetic=1 if run.synthetic else 0,
                timestamp=run.timestamp,
                payload=run.model_dump(mode="json"),
            )
        )

    def record_benchmark(self, record: BenchmarkRecord, *, timestamp: str) -> None:
        """Persist one reproducible benchmark record."""
        self.session.merge(
            orm.BenchmarkRow(
                experiment_id=record.experiment_id,
                scenario=record.scenario,
                spacecraft_id=record.spacecraft_id,
                seed=record.seed,
                record_count=record.record_count,
                synthetic=1 if record.synthetic else 0,
                metrics=record.metrics.model_dump(mode="json"),
                injected_faults=list(record.injected_faults),
                detected_anomalies=list(record.detected_anomalies),
                incidents=list(record.incidents),
                timestamp=timestamp,
                payload=record.model_dump(mode="json"),
            )
        )

    def persist_step(
        self,
        *,
        anomalies: list[AnomalySignal],
        correlations: list[Correlation],
        incidents: list[Incident],
        timestamp: str,
    ) -> None:
        """Persist the artifacts produced by one pipeline step in a fixed order."""
        for anomaly in anomalies:
            self.record_anomaly(anomaly)
        for correlation in correlations:
            self.record_correlation(correlation, timestamp=timestamp)
        for incident in incidents:
            self.record_incident(incident)

    # --- reads -------------------------------------------------------- #
    def anomalies(
        self,
        *,
        spacecraft_id: str | None = None,
        subsystem: str | None = None,
        severity: str | None = None,
        anomaly_class: str | None = None,
    ) -> list[orm.AnomalyRow]:
        query = self.session.query(orm.AnomalyRow)
        if spacecraft_id:
            query = query.filter(orm.AnomalyRow.spacecraft_id == spacecraft_id)
        if subsystem:
            query = query.filter(orm.AnomalyRow.subsystem == subsystem)
        if severity:
            query = query.filter(orm.AnomalyRow.severity == severity)
        if anomaly_class:
            query = query.filter(orm.AnomalyRow.anomaly_class == anomaly_class)
        return query.order_by(orm.AnomalyRow.observed_at_s, orm.AnomalyRow.anomaly_id).all()

    def incidents(
        self,
        *,
        spacecraft_id: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        priority_level: str | None = None,
    ) -> list[orm.IncidentRow]:
        query = self.session.query(orm.IncidentRow)
        if spacecraft_id:
            query = query.filter(orm.IncidentRow.spacecraft_id == spacecraft_id)
        if status:
            query = query.filter(orm.IncidentRow.status == status)
        if severity:
            query = query.filter(orm.IncidentRow.severity == severity)
        if priority_level:
            query = query.filter(orm.IncidentRow.priority_level == priority_level)
        return query.order_by(orm.IncidentRow.last_update_s, orm.IncidentRow.incident_id).all()

    def correlations(
        self,
        *,
        spacecraft_id: str | None = None,
        kind: str | None = None,
    ) -> list[orm.CorrelationRow]:
        query = self.session.query(orm.CorrelationRow)
        if spacecraft_id:
            query = query.filter(orm.CorrelationRow.spacecraft_id == spacecraft_id)
        if kind:
            query = query.filter(orm.CorrelationRow.kind == kind)
        return query.order_by(orm.CorrelationRow.timestamp, orm.CorrelationRow.correlation_id).all()

    def runs(self, *, spacecraft_id: str | None = None, scenario: str | None = None) -> list[orm.IntelligenceRunRow]:
        query = self.session.query(orm.IntelligenceRunRow)
        if spacecraft_id:
            query = query.filter(orm.IntelligenceRunRow.spacecraft_id == spacecraft_id)
        if scenario:
            query = query.filter(orm.IntelligenceRunRow.scenario == scenario)
        return query.order_by(orm.IntelligenceRunRow.timestamp, orm.IntelligenceRunRow.run_id).all()

    def benchmarks(self, *, scenario: str | None = None) -> list[orm.BenchmarkRow]:
        query = self.session.query(orm.BenchmarkRow)
        if scenario:
            query = query.filter(orm.BenchmarkRow.scenario == scenario)
        return query.order_by(orm.BenchmarkRow.timestamp, orm.BenchmarkRow.experiment_id).all()

    def get_incident(self, incident_id: str) -> orm.IncidentRow | None:
        return self.session.get(orm.IncidentRow, incident_id)

    def get_run(self, run_id: str) -> orm.IntelligenceRunRow | None:
        return self.session.get(orm.IntelligenceRunRow, run_id)
