"""SQLAlchemy ORM tables for the authoritative persistence store.

These tables persist what the architecture requires to be durable and auditable:
spacecraft state snapshots, telemetry, missions, events, actions/execution
records, simulations, faults, and experiment runs.

Semi-structured payloads are stored as JSON columns. Timestamps are ISO-8601 UTC
strings (stored as text for portability across SQLite/PostgreSQL).
"""
from __future__ import annotations

from sqlalchemy import JSON, Boolean, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all ORBIT-X tables."""


class SpacecraftStateRow(Base):
    __tablename__ = "spacecraft_states"

    state_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class TelemetryRow(Base):
    __tablename__ = "telemetry"

    telemetry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    source: Mapped[str] = mapped_column(String(16))
    quality: Mapped[str] = mapped_column(String(16), default="GOOD")
    payload: Mapped[dict] = mapped_column(JSON)


class MissionRow(Base):
    __tablename__ = "missions"

    mission_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mission_type: Mapped[str] = mapped_column(String(48), index=True)
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), index=True)
    priority: Mapped[str] = mapped_column(String(16), default="NORMAL")
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    completed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class EventRow(Base):
    __tablename__ = "events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    sequence: Mapped[int] = mapped_column(Integer, index=True)
    type: Mapped[str] = mapped_column(String(48), index=True)
    source_subsystem: Mapped[str] = mapped_column(String(32))
    source_component: Mapped[str] = mapped_column(String(64))
    mission_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    severity: Mapped[str] = mapped_column(String(16), default="INFO")
    payload: Mapped[dict] = mapped_column(JSON)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)


class ActionRow(Base):
    __tablename__ = "actions"

    action_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    tool_name: Mapped[str] = mapped_column(String(48), index=True)
    risk_class: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(24), index=True)
    proposed: Mapped[dict] = mapped_column(JSON)
    gate: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40))
    executed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class SimulationRow(Base):
    __tablename__ = "simulations"

    simulation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    action_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(24))
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40))


class FaultRow(Base):
    __tablename__ = "faults"

    fault_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    fault_type: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    injected: Mapped[int] = mapped_column(Integer, default=1)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40))


class ExperimentRow(Base):
    __tablename__ = "experiments"

    experiment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), index=True)
    scenario: Mapped[str] = mapped_column(String(48), index=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mission_success: Mapped[float | None] = mapped_column(Float, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    timestamp: Mapped[str] = mapped_column(String(40))


class TelemetryQualityRow(Base):
    """Per-sample telemetry quality verdict (Phase 2 §6): one row per assessed sample."""

    __tablename__ = "telemetry_quality"

    telemetry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    verdict: Mapped[str] = mapped_column(String(16), index=True)
    problems: Mapped[list] = mapped_column(JSON)
    assessed_at_s: Mapped[float] = mapped_column(Float)
    timestamp: Mapped[str] = mapped_column(String(40))


class TwinSnapshotRow(Base):
    """Immutable, versioned digital-twin snapshots (Phase 2 §16)."""

    __tablename__ = "twin_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, index=True)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    sim_time_s: Mapped[float] = mapped_column(Float)
    provenance: Mapped[dict] = mapped_column(JSON)
    state: Mapped[dict] = mapped_column(JSON)
    health: Mapped[dict] = mapped_column(JSON)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TwinStateVersionRow(Base):
    """One row per twin state version (Phase 2 §4, §7)."""

    __tablename__ = "twin_state_versions"

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, index=True)
    timestamp: Mapped[str] = mapped_column(String(40))
    sim_time_s: Mapped[float] = mapped_column(Float)
    mode: Mapped[str] = mapped_column(String(24))
    provenance: Mapped[dict] = mapped_column(JSON)
    health: Mapped[dict] = mapped_column(JSON)
    payload: Mapped[dict] = mapped_column(JSON)


class TwinHealthReportRow(Base):
    """Per-subsystem deterministic health report row (Phase 2 §5)."""

    __tablename__ = "twin_health_reports"

    report_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    subsystem: Mapped[str] = mapped_column(String(32), index=True)
    health: Mapped[str] = mapped_column(String(16))
    computed_at_s: Mapped[float] = mapped_column(Float)
    reasons: Mapped[list] = mapped_column(JSON)
    faults: Mapped[list] = mapped_column(JSON)
    timestamp: Mapped[str] = mapped_column(String(40))


class TwinFaultRow(Base):
    """Twin-tracked deterministic fault record (Phase 2 §6)."""

    __tablename__ = "twin_faults"

    fault_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    subsystem: Mapped[str] = mapped_column(String(32))
    fault_type: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    activated_at_s: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="injected")
    payload: Mapped[dict] = mapped_column(JSON)
    resolved: Mapped[int] = mapped_column(Integer, default=0, index=True)
    resolved_at_s: Mapped[float | None] = mapped_column(Float, nullable=True)


class AnomalyRow(Base):
    """A detected telemetry anomaly (Phase 3 §10): evidence, never a diagnosis."""

    __tablename__ = "anomalies"

    anomaly_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    subsystem: Mapped[str] = mapped_column(String(32), index=True)
    metric: Mapped[str] = mapped_column(String(48), index=True)
    detector: Mapped[str] = mapped_column(String(24))
    anomaly_class: Mapped[str] = mapped_column(String(24), index=True)
    severity: Mapped[str] = mapped_column(String(16), index=True)
    evidence: Mapped[str] = mapped_column(String(16))
    observed_at_s: Mapped[float] = mapped_column(Float, index=True)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class CorrelationRow(Base):
    """A deterministic association between anomalies (Phase 3 §12–13).

    Correlation is recorded as *association*, never causation.
    """

    __tablename__ = "correlations"

    correlation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    time_span_s: Mapped[float] = mapped_column(Float)
    window_s: Mapped[float] = mapped_column(Float)
    anomaly_ids: Mapped[list] = mapped_column(JSON)
    subsystems: Mapped[list] = mapped_column(JSON)
    metrics: Mapped[list] = mapped_column(JSON)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class IncidentRow(Base):
    """A formed operational incident (Phase 3 §14).

    ``status`` is an intelligence lifecycle status; ``RESOLVED`` never implies the
    spacecraft fault was autonomously repaired.
    """

    __tablename__ = "incidents"

    incident_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True)
    severity: Mapped[str] = mapped_column(String(16), index=True)
    correlation_key: Mapped[str] = mapped_column(String(80), index=True)
    primary_subsystem: Mapped[str] = mapped_column(String(32), index=True)
    primary_metric: Mapped[str] = mapped_column(String(48))
    anomaly_class: Mapped[str] = mapped_column(String(24))
    priority_level: Mapped[str] = mapped_column(String(16), index=True)
    priority_score: Mapped[float] = mapped_column(Float)
    update_count: Mapped[int] = mapped_column(Integer, default=1)
    start_s: Mapped[float] = mapped_column(Float)
    last_update_s: Mapped[float] = mapped_column(Float, index=True)
    start_time: Mapped[str] = mapped_column(String(40))
    last_update: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class IntelligenceRunRow(Base):
    """Machine-readable outcome of one intelligence run (Phase 3 §23–24)."""

    __tablename__ = "intelligence_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    scenario: Mapped[str] = mapped_column(String(48), index=True)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    anomaly_count: Mapped[int] = mapped_column(Integer, default=0)
    correlation_count: Mapped[int] = mapped_column(Integer, default=0)
    incident_count: Mapped[int] = mapped_column(Integer, default=0)
    ground_truth_faults: Mapped[list] = mapped_column(JSON)
    metrics: Mapped[dict] = mapped_column(JSON)
    synthetic: Mapped[int] = mapped_column(Integer, default=1)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class BenchmarkRow(Base):
    """A reproducible research benchmark record (Phase 3 §23, §35)."""

    __tablename__ = "intelligence_benchmarks"

    experiment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scenario: Mapped[str] = mapped_column(String(48), index=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    seed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    synthetic: Mapped[int] = mapped_column(Integer, default=1)
    metrics: Mapped[dict] = mapped_column(JSON)
    injected_faults: Mapped[list] = mapped_column(JSON)
    detected_anomalies: Mapped[list] = mapped_column(JSON)
    incidents: Mapped[list] = mapped_column(JSON)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class OperatorRow(Base):
    """Authenticated human operators & RBAC roles (Phase 4C)."""

    __tablename__ = "operators"

    operator_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(24), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(String(40))


class AiProposalRow(Base):
    """Durable, immutable-hashed AI DecisionProposal record (Phase 4C)."""

    __tablename__ = "ai_proposals"

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal_version: Mapped[int] = mapped_column(Integer, default=1)
    proposal_hash: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_id: Mapped[str] = mapped_column(String(64))
    validation_status: Mapped[str] = mapped_column(String(32), index=True)
    safety_status: Mapped[str] = mapped_column(String(24), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class ApprovalRequestRow(Base):
    """Human-in-the-Loop approval request with atomic status & idempotency keys (Phase 4C)."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_approval_idempotency_key"),
        UniqueConstraint("execution_idempotency_key", name="uq_execution_idempotency_key"),
    )

    approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(String(64), index=True)
    proposal_version: Mapped[int] = mapped_column(Integer, default=1)
    proposal_hash: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    requester_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), index=True)
    required_role: Mapped[str] = mapped_column(String(24), default="OPERATOR")
    safety_evaluation_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    execution_idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    state_version_at_approval: Mapped[int | None] = mapped_column(Integer, nullable=True)
    battery_soc_at_approval: Mapped[float | None] = mapped_column(Float, nullable=True)
    operational_mode_at_approval: Mapped[str | None] = mapped_column(String(24), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), index=True)
    expires_at: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ApprovalDecisionRow(Base):
    """Append-only human approval/rejection decision record (Phase 4C)."""

    __tablename__ = "approval_decisions"

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    approval_id: Mapped[str] = mapped_column(String(64), index=True)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    actor_role: Mapped[str] = mapped_column(String(24))
    decision: Mapped[str] = mapped_column(String(16))
    proposal_hash_at_decision: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, default="")
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)


class ApprovalAuditRow(Base):
    """Append-only audit trail for approval & execution transitions (Phase 4C)."""

    __tablename__ = "approval_audit_records"

    audit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    approval_id: Mapped[str] = mapped_column(String(64), index=True)
    proposal_id: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(48), index=True)
    actor_id: Mapped[str] = mapped_column(String(64), index=True)
    actor_role: Mapped[str] = mapped_column(String(24))
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24))
    proposal_hash: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)


class OrchestrationRunRow(Base):
    """Durable Phase 5 Meta-Agent & Multi-Agent Orchestration run trace."""

    __tablename__ = "orchestration_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    spacecraft_id: Mapped[str] = mapped_column(String(64), index=True)
    strategy: Mapped[str] = mapped_column(String(32), index=True)
    team_status: Mapped[str] = mapped_column(String(24), index=True)
    proposal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class ModelInferenceTraceRow(Base):
    """Append-only Phase 6 model routing and inference observability trace."""

    __tablename__ = "model_inference_traces"

    trace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str] = mapped_column(String(64), index=True)
    task_type: Mapped[str] = mapped_column(String(48))
    routing_strategy: Mapped[str] = mapped_column(String(32), index=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_result: Mapped[str] = mapped_column(String(32))
    timestamp: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)


class GlobalResourceReservationRow(Base):
    """Cross-request / cross-process global GPU/RAM/concurrency lease (Phase 6.3.3.3–6.3.3.4)."""

    __tablename__ = "global_resource_reservations"

    reservation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    owner_pid: Mapped[int] = mapped_column(Integer, index=True)
    owner_host: Mapped[str] = mapped_column(String(128), default="localhost")
    owner_instance_id: Mapped[str] = mapped_column(String(160), default="", index=True)
    model_id: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    vram_mb: Mapped[int] = mapped_column(Integer, default=0)
    ram_mb: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), index=True)
    renewal_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at_epoch: Mapped[float] = mapped_column(Float)
    expires_at_epoch: Mapped[float] = mapped_column(Float, index=True)
    released_at_epoch: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40))
