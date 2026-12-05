"""Shared canonical enumerations.

All enums use string values so they serialize cleanly to JSON and are stable in
the wire schema and the database.
"""
from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    """String enum with a readable ``__str__``."""

    def __str__(self) -> str:  # pragma: no cover - trivial
        return str(self.value)


# --- Mission ---------------------------------------------------------------
class MissionType(StrEnum):
    OBSERVE_TARGET = "OBSERVE_TARGET"
    CONSTELLATION_COORD = "CONSTELLATION_COORD"
    FAULT_RECOVERY = "FAULT_RECOVERY"
    OTHER = "OTHER"


class MissionStatus(StrEnum):
    CREATED = "CREATED"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ABORTED = "ABORTED"
    PAUSED = "PAUSED"


class MissionPhase(StrEnum):
    INIT = "INIT"
    ANALYSIS = "ANALYSIS"
    PLANNING = "PLANNING"
    EXECUTION = "EXECUTION"
    RECOVERY = "RECOVERY"
    SAFE_HOLD = "SAFE_HOLD"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Priority(StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# --- Spacecraft / subsystems ----------------------------------------------
class OperatingMode(StrEnum):
    NOMINAL = "NOMINAL"
    SAFE = "SAFE"
    LOW_POWER = "LOW_POWER"
    IMAGING = "IMAGING"
    FAULT = "FAULT"


class HealthStatus(StrEnum):
    HEALTHY = "HEALTHY"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class OrbitRegime(StrEnum):
    LEO = "LEO"
    MEO = "MEO"
    GEO = "GEO"
    OTHER = "OTHER"


class PowerMode(StrEnum):
    NOMINAL = "NOMINAL"
    LOW_POWER = "LOW_POWER"
    SAFE = "SAFE"


class ThermalStatus(StrEnum):
    NOMINAL = "NOMINAL"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class LinkStatus(StrEnum):
    UP = "UP"
    DOWN = "DOWN"
    DEGRADED = "DEGRADED"


class PayloadMode(StrEnum):
    STANDBY = "STANDBY"
    READY = "READY"
    IMAGING = "IMAGING"
    FAULT = "FAULT"
    OFF = "OFF"


class TargetStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    VISIBLE = "VISIBLE"
    NOT_VISIBLE = "NOT_VISIBLE"
    INVALID = "INVALID"


# --- Telemetry -------------------------------------------------------------
class TelemetrySource(StrEnum):
    SIMULATED = "SIMULATED"
    REAL = "REAL"


class Quality(StrEnum):
    GOOD = "GOOD"
    DEGRADED = "DEGRADED"
    BAD = "BAD"


# --- Digital Twin (Phase 2) -------------------------------------------------
class StateProvenance(StrEnum):
    """Typed provenance for a twin value: where did this value come from?

    - ``OBSERVED``: direct telemetry measurement.
    - ``ESTIMATED``: best-estimate derived from measurements/models.
    - ``PREDICTED``: output of the deterministic simulator (never authoritative).
    - ``EXECUTED``: post-approval authoritative result of an executed action.
    - ``TWIN``: coherent combination produced by the digital twin itself.
    """

    OBSERVED = "OBSERVED"
    ESTIMATED = "ESTIMATED"
    PREDICTED = "PREDICTED"
    EXECUTED = "EXECUTED"
    TWIN = "TWIN"


class TelemetryQuality(StrEnum):
    """Per-measurement telemetry quality verdict (never silently discarded)."""

    VALID = "VALID"
    MISSING = "MISSING"
    STALE = "STALE"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    INVALID = "INVALID"


class TwinMode(StrEnum):
    """Operational mode of the digital twin (state-transition model).

    Deterministic chain: NOMINAL -> DEGRADED -> SAFE -> RECOVERY -> NOMINAL,
    with FAULT reached on subsystem faults. Recovery is never autonomous.
    """

    NOMINAL = "NOMINAL"
    DEGRADED = "DEGRADED"
    SAFE = "SAFE"
    FAULT = "FAULT"
    RECOVERY = "RECOVERY"


class SubsystemName(StrEnum):
    ORBIT = "ORBIT"
    ATTITUDE = "ATTITUDE"
    POWER = "POWER"
    THERMAL = "THERMAL"
    COMMUNICATION = "COMMUNICATION"
    PAYLOAD = "PAYLOAD"


class SubsystemHealth(StrEnum):
    """Deterministic per-subsystem health verdict."""

    NOMINAL = "NOMINAL"
    DEGRADED = "DEGRADED"
    WARNING = "WARNING"
    FAULT = "FAULT"
    UNKNOWN = "UNKNOWN"


class UpdateKind(StrEnum):
    """Kind of a state update applied to the digital twin."""

    TELEMETRY = "TELEMETRY"
    DERIVED = "DERIVED"
    SIMULATED = "SIMULATED"
    EXECUTED = "EXECUTED"


class DeviationKind(StrEnum):
    """Deterministic deviation classes detected by the deviation engine."""

    BATTERY_DRAIN_TOO_FAST = "BATTERY_DRAIN_TOO_FAST"
    TEMPERATURE_OUT_OF_RANGE = "TEMPERATURE_OUT_OF_RANGE"
    POINTING_ERROR = "POINTING_ERROR"
    COMMS_UNAVAILABLE = "COMMS_UNAVAILABLE"
    STALE_TELEMETRY = "STALE_TELEMETRY"
    GENERATION_BELOW_EXPECTED = "GENERATION_BELOW_EXPECTED"


# --- Faults ----------------------------------------------------------------
class FaultType(StrEnum):
    LOW_BATTERY = "LOW_BATTERY"
    THERMAL_OVERHEAT = "THERMAL_OVERHEAT"
    ATTITUDE_DEGRADATION = "ATTITUDE_DEGRADATION"
    COMMUNICATION_LOSS = "COMMUNICATION_LOSS"
    SENSOR_FAILURE = "SENSOR_FAILURE"
    POWER_GENERATION_DROP = "POWER_GENERATION_DROP"
    ACTUATOR_FAILURE = "ACTUATOR_FAILURE"
    OTHER = "OTHER"


class Severity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# --- Telemetry intelligence (Phase 3) --------------------------------------
class DetectorKind(StrEnum):
    """Deterministic anomaly detectors (Phase 3 §9).

    Each detector answers "is this behaviour unusual?" using a documented,
    reproducible rule. ``PERSISTENCE`` is applied on top of the others: it turns
    a *sustained* condition into an anomaly while a single noisy reading stays an
    isolated observation.
    """

    THRESHOLD = "THRESHOLD"
    ZSCORE = "ZSCORE"
    RATE_OF_CHANGE = "RATE_OF_CHANGE"
    PERSISTENCE = "PERSISTENCE"


class AnomalyClass(StrEnum):
    """Whether an anomaly concerns the spacecraft or the data about it.

    ``PHYSICAL_ANOMALY`` is produced only from *valid* telemetry and describes
    spacecraft behaviour. ``DATA_QUALITY_ANOMALY`` describes a telemetry problem
    (missing/stale/invalid/out-of-envelope) and must never be reported as a
    physical spacecraft failure (Phase 3 §18).
    """

    PHYSICAL_ANOMALY = "PHYSICAL_ANOMALY"
    DATA_QUALITY_ANOMALY = "DATA_QUALITY_ANOMALY"


class EvidenceStrength(StrEnum):
    """Deterministic evidence/confidence strength (Phase 3 §11).

    Distinct from :class:`Severity`: severity says *how bad*, evidence says *how
    well supported*. The strength is derived only from reproducible quantities
    (number of corroborating samples, number of independent detectors agreeing,
    and cross-subsystem corroboration) — never from an arbitrary AI score.
    """

    WEAK = "WEAK"
    MODERATE = "MODERATE"
    STRONG = "STRONG"


class IncidentStatus(StrEnum):
    """Lifecycle of an intelligence incident (Phase 3 §14).

    ``RESOLVED`` means the *intelligence* incident is closed on deterministic
    evidence or explicit external input. It must never be interpreted as the
    spacecraft fault having been autonomously fixed.
    """

    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    CONTAINED = "CONTAINED"
    RESOLVED = "RESOLVED"


class CorrelationKind(StrEnum):
    """Deterministic temporal relationship between anomalies (Phase 3 §12–13).

    Correlation is *association*, never causation: two anomalies may be
    temporally associated without either having caused the other.
    """

    SIMULTANEOUS = "SIMULTANEOUS"
    NEAR_SIMULTANEOUS = "NEAR_SIMULTANEOUS"
    REPEATED = "REPEATED"
    ESCALATING = "ESCALATING"
    FOLLOWED_BY = "FOLLOWED_BY"


# --- Actions / safety ------------------------------------------------------
class RiskClass(StrEnum):
    READ = "READ"
    STATE_CHANGING = "STATE_CHANGING"
    HIGH_RISK = "HIGH_RISK"


class ActionStatus(StrEnum):
    PROPOSED = "PROPOSED"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    SUPERSEDED = "SUPERSEDED"


class GateDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PENDING_HUMAN = "PENDING_HUMAN"


class GateStage(StrEnum):
    SCHEMA = "schema"
    PERMISSION = "permission"
    CONSTRAINT = "constraint"
    POLICY = "policy"
    SIMULATION = "simulation"
    VERIFICATION = "verification"
    HUMAN_APPROVAL = "human_approval"
    EXECUTION = "execution"


# --- Agents ----------------------------------------------------------------
class AgentStatus(StrEnum):
    INACTIVE = "INACTIVE"
    ACTIVE = "ACTIVE"
    BUSY = "BUSY"
    ERROR = "ERROR"
    DRAINING = "DRAINING"


class AgentHealth(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNHEALTHY = "UNHEALTHY"


class TaskKind(StrEnum):
    TASK = "TASK"
    ANALYSIS = "ANALYSIS"
    PROPOSAL = "PROPOSAL"
    CRITIQUE = "CRITIQUE"
    RECOVERY_PLAN = "RECOVERY_PLAN"


class ResultStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"
    ABORTED = "ABORTED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


# --- Simulation ------------------------------------------------------------
class SimulationStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    DIVERGED = "DIVERGED"
    CANCELLED = "CANCELLED"


# --- Events ----------------------------------------------------------------
class EventSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class EventSubsystem(StrEnum):
    META_AGENT = "META_AGENT"
    TEAM_FORMATION = "TEAM_FORMATION"
    DIGITAL_TWIN = "DIGITAL_TWIN"
    AGENT_RUNTIME = "AGENT_RUNTIME"
    PLANNER = "PLANNER"
    TOOL_RUNTIME = "TOOL_RUNTIME"
    MEMORY = "MEMORY"
    RAG = "RAG"
    SIMULATION = "SIMULATION"
    TELEMETRY = "TELEMETRY"
    INTELLIGENCE = "INTELLIGENCE"
    EVENT_SYSTEM = "EVENT_SYSTEM"
    SAFETY = "SAFETY"
    VERIFIER = "VERIFIER"
    EXECUTION = "EXECUTION"
    EXPERIMENT = "EXPERIMENT"
    OBSERVABILITY = "OBSERVABILITY"
    FRONTEND = "FRONTEND"
    OPERATOR = "OPERATOR"


class EventType(StrEnum):
    # Mission lifecycle
    MISSION_CREATED = "MISSION_CREATED"
    MISSION_STARTED = "MISSION_STARTED"
    MISSION_COMPLETED = "MISSION_COMPLETED"
    MISSION_FAILED = "MISSION_FAILED"
    MISSION_ABORTED = "MISSION_ABORTED"
    MISSION_PAUSED = "MISSION_PAUSED"
    # Telemetry / state
    TELEMETRY_RECEIVED = "TELEMETRY_RECEIVED"
    STATE_UPDATED = "STATE_UPDATED"
    ANOMALY_DETECTED = "ANOMALY_DETECTED"
    FAULT_INJECTED = "FAULT_INJECTED"
    # Agents
    AGENT_ACTIVATED = "AGENT_ACTIVATED"
    AGENT_DEACTIVATED = "AGENT_DEACTIVATED"
    AGENT_RESULT_PRODUCED = "AGENT_RESULT_PRODUCED"
    AGENT_HANDOFF = "AGENT_HANDOFF"
    TEAM_FORMATION_REQUESTED = "TEAM_FORMATION_REQUESTED"
    TEAM_FORMED = "TEAM_FORMED"
    # Tasks / plans
    TASK_CREATED = "TASK_CREATED"
    TASK_COMPLETED = "TASK_COMPLETED"
    PLAN_CREATED = "PLAN_CREATED"
    PLAN_REJECTED = "PLAN_REJECTED"
    REPLAN_TRIGGERED = "REPLAN_TRIGGERED"
    # Simulation
    SIMULATION_STARTED = "SIMULATION_STARTED"
    SIMULATION_COMPLETED = "SIMULATION_COMPLETED"
    SIMULATION_FAILED = "SIMULATION_FAILED"
    # Actions / safety gate
    ACTION_PROPOSED = "ACTION_PROPOSED"
    ACTION_REJECTED = "ACTION_REJECTED"
    ACTION_SIMULATED = "ACTION_SIMULATED"
    ACTION_VERIFIED = "ACTION_VERIFIED"
    ACTION_EXECUTED = "ACTION_EXECUTED"
    COMMAND_PROPOSED = "COMMAND_PROPOSED"
    COMMAND_EXECUTED = "COMMAND_EXECUTED"
    SAFETY_CHECK_STARTED = "SAFETY_CHECK_STARTED"
    SAFETY_APPROVED = "SAFETY_APPROVED"
    SAFETY_REJECTED = "SAFETY_REJECTED"
    SAFETY_VIOLATION = "SAFETY_VIOLATION"
    EXECUTION_FAILURE = "EXECUTION_FAILURE"
    SAFE_MODE_ENTERED = "SAFE_MODE_ENTERED"
    SAFE_MODE_EXITED = "SAFE_MODE_EXITED"
    # Tools
    TOOL_CALL_STARTED = "TOOL_CALL_STARTED"
    TOOL_CALL_COMPLETED = "TOOL_CALL_COMPLETED"
    TOOL_CALL_REJECTED = "TOOL_CALL_REJECTED"
    # Digital twin / state engine (Phase 2)
    STATE_TRANSITIONED = "STATE_TRANSITIONED"
    HEALTH_CHANGED = "HEALTH_CHANGED"
    FAULT_ACTIVATED = "FAULT_ACTIVATED"
    FAULT_RESOLVED = "FAULT_RESOLVED"
    DEVIATION_DETECTED = "DEVIATION_DETECTED"
    SNAPSHOT_CREATED = "SNAPSHOT_CREATED"
    # Telemetry intelligence (Phase 3) — deterministic detection → incident flow.
    ANOMALY_UPDATED = "ANOMALY_UPDATED"
    CORRELATION_DETECTED = "CORRELATION_DETECTED"
    INCIDENT_OPENED = "INCIDENT_OPENED"
    INCIDENT_UPDATED = "INCIDENT_UPDATED"
    INCIDENT_ESCALATED = "INCIDENT_ESCALATED"
    INCIDENT_RESOLVED = "INCIDENT_RESOLVED"
    DATA_QUALITY_ALERT = "DATA_QUALITY_ALERT"
    # Human-in-the-Loop Authorization & Controlled Execution (Phase 4C)
    APPROVAL_REQUESTED = "APPROVAL_REQUESTED"
    APPROVAL_GRANTED = "APPROVAL_GRANTED"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    APPROVAL_REVOKED = "APPROVAL_REVOKED"
    EXECUTION_REQUESTED = "EXECUTION_REQUESTED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    EXECUTION_REJECTED = "EXECUTION_REJECTED"
