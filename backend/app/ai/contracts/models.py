"""Canonical Phase 4 Pydantic contracts (docs/PHASE_4_AGENT_CONTRACT.md)."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AiPermissionLevel(str, Enum):
    """AI tool permission levels (PHASE_4_TOOL_CONTRACT.md §5)."""

    READ_ONLY = "READ_ONLY"
    SIMULATION_ONLY = "SIMULATION_ONLY"
    PROPOSAL_ONLY = "PROPOSAL_ONLY"


class ContextTrigger(str, Enum):
    """What triggered a context assembly / reasoning run."""

    SCHEDULED = "SCHEDULED"
    ANOMALY = "ANOMALY"
    OPERATOR = "OPERATOR"
    REPLAN_REQUEST = "REPLAN_REQUEST"


class ProvenanceSubsystem(str, Enum):
    TELEMETRY = "TELEMETRY"
    TWIN = "TWIN"
    INTELLIGENCE = "INTELLIGENCE"
    SIMULATION = "SIMULATION"
    POLICY = "POLICY"
    MISSION = "MISSION"


class EpistemicKind(str, Enum):
    OBSERVED = "OBSERVED"
    DERIVED = "DERIVED"
    PREDICTED = "PREDICTED"


class SourceKind(str, Enum):
    SIMULATED = "SIMULATED"
    REAL = "REAL"


class ClaimCategory(str, Enum):
    """Mandatory epistemic separation (PHASE_4_AGENT_CONTRACT.md §6.1)."""

    FACT = "FACT"
    INFERENCE = "INFERENCE"
    ASSUMPTION = "ASSUMPTION"
    PROPOSAL = "PROPOSAL"


class ProposalValidationStatus(str, Enum):
    UNTESTED = "UNTESTED"
    VALID = "VALID"
    INVALID = "INVALID"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ProposalSafetyStatus(str, Enum):
    UNCHECKED = "UNCHECKED"
    PASSED = "PASSED"
    REJECTED = "REJECTED"
    PENDING_HUMAN = "PENDING_HUMAN"


class Provenance(BaseModel):
    """Traceability record for every material input to the AI layer."""

    model_config = ConfigDict(extra="forbid")

    ref_id: str
    source_subsystem: ProvenanceSubsystem
    source_record_id: str | None = None
    observation_timestamp: str
    state_version: int | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    quality: str | None = None
    data_freshness_s: float = Field(ge=0.0)
    epistemic: EpistemicKind
    source_kind: SourceKind = SourceKind.SIMULATED
    correlation_ref: str | None = None
    incident_ref: str | None = None


class ProvenanceEnvelope(BaseModel):
    """Collection of provenance references carried by AiContext."""

    model_config = ConfigDict(extra="forbid")

    refs: list[Provenance] = Field(default_factory=list)

    def ref_ids(self) -> set[str]:
        return {r.ref_id for r in self.refs}


class Omission(BaseModel):
    """Explicit marker for truncated or unavailable context data."""

    model_config = ConfigDict(extra="forbid")

    section: str
    reason: str
    omitted_count: int = Field(default=0, ge=0)


class MissionContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mission_id: str
    mission_type: str
    objective: str
    priority: str = "NORMAL"
    deadline: str | None = None
    constraints: list[dict[str, Any]] = Field(default_factory=list)


class SpacecraftContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spacecraft_id: str
    operational_mode: str
    health_status: str
    orbit_state: dict[str, Any]
    attitude_state: dict[str, Any]
    power_state: dict[str, Any]
    thermal_state: dict[str, Any]
    communication_state: dict[str, Any]
    payload_state: dict[str, Any]
    health_state: dict[str, Any]


class TelemetryContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recent_signals: list[dict[str, Any]] = Field(default_factory=list)
    data_quality: dict[str, Any] = Field(default_factory=dict)
    anomalies: list[dict[str, Any]] = Field(default_factory=list)


class IncidentContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_incidents: list[dict[str, Any]] = Field(default_factory=list)
    highest_severity: str | None = None
    priorities: list[dict[str, Any]] = Field(default_factory=list)
    correlations: list[dict[str, Any]] = Field(default_factory=list)


class ResourceContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    battery: dict[str, Any] = Field(default_factory=dict)
    communication_budget: dict[str, Any] = Field(default_factory=dict)
    computational_budget: dict[str, Any] = Field(default_factory=dict)
    mission_time: dict[str, Any] = Field(default_factory=dict)
    available_tools: list[str] = Field(default_factory=list)


class SafetyContext(BaseModel):
    """Informational mirror of safety policies — never grants or waives authority."""

    model_config = ConfigDict(extra="forbid")

    forbidden_actions: list[str] = Field(default_factory=list)
    hard_constraints: list[dict[str, Any]] = Field(default_factory=list)
    approval_requirements: list[str] = Field(default_factory=list)


class HistoricalContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relevant_previous_incidents: list[str] = Field(default_factory=list)
    previous_decisions: list[str] = Field(default_factory=list)
    previous_outcomes: list[str] = Field(default_factory=list)


class AiContext(BaseModel):
    """Read-only, provenance-tagged projection handed to the Mission Reasoning Agent."""

    model_config = ConfigDict(extra="forbid")

    context_id: str
    generated_at: str
    trace_id: str
    state_version: int = Field(ge=0)
    trigger: ContextTrigger
    mission: MissionContext
    spacecraft: SpacecraftContext
    telemetry: TelemetryContext
    incidents: IncidentContext
    resources: ResourceContext
    safety: SafetyContext
    history: HistoricalContext = Field(default_factory=HistoricalContext)
    provenance: ProvenanceEnvelope
    omissions: list[Omission] = Field(default_factory=list)


class Assumption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: ClaimCategory = ClaimCategory.ASSUMPTION
    statement: str
    testable_by: str | None = None


class ProposedActionRef(BaseModel):
    """Inert reference to a candidate action — never an execution command."""

    model_config = ConfigDict(extra="forbid")

    category: ClaimCategory = ClaimCategory.PROPOSAL
    proposal_ref_id: str
    spacecraft_id: str
    tool_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    rationale: str
    expected_effects: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class ExpectedOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: ClaimCategory = ClaimCategory.INFERENCE
    summary: str
    premise_refs: list[str] = Field(default_factory=list)


class RiskItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: ClaimCategory = ClaimCategory.INFERENCE
    description: str
    severity: str = "MEDIUM"
    mitigation: str | None = None


class ConstraintCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    constraint_name: str
    satisfied: bool
    detail: str = ""


class ToolCallRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str
    permission_level: AiPermissionLevel
    arguments: dict[str, Any] = Field(default_factory=dict)
    succeeded: bool
    provenance_ref_id: str | None = None


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: ClaimCategory = ClaimCategory.FACT
    provenance_ref_id: str
    claim: str


class UncertaintyItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str
    reason: str
    impact: str = "MEDIUM"


class GateEvaluationRecord(BaseModel):
    """Authoritative ExecutionGate evaluation attached after validation (never model-authored)."""

    model_config = ConfigDict(extra="forbid")

    proposal_ref_id: str
    tool_name: str
    decision: str
    rejected_stage: str | None = None
    rejected_reason: str | None = None
    simulation_id: str | None = None
    human_approval_required: bool = False
    checks: list[dict[str, Any]] = Field(default_factory=list)


class DecisionProposal(BaseModel):
    """Inert, epistemically-separated proposal emitted by Mission Reasoning Agent."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str
    proposal_version: int = 1
    proposal_hash: str | None = None
    mission_id: str
    agent_id: str
    objective: str
    situation_summary: str
    situation_category: ClaimCategory = ClaimCategory.INFERENCE
    assumptions: list[Assumption] = Field(default_factory=list)
    proposed_actions: list[ProposedActionRef] = Field(default_factory=list)
    expected_outcomes: list[ExpectedOutcome] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    constraints_checked: list[ConstraintCheck] = Field(default_factory=list)
    tools_used: list[ToolCallRef] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: list[UncertaintyItem] = Field(default_factory=list)
    requires_human_approval: bool = True
    validation_status: ProposalValidationStatus = ProposalValidationStatus.UNTESTED
    safety_status: ProposalSafetyStatus = ProposalSafetyStatus.UNCHECKED
    gate_evaluations: list[GateEvaluationRecord] = Field(default_factory=list)
    refusal_reason: str | None = None
    timestamp: str


class AiRunTrace(BaseModel):
    """Append-only observability record for one AI reasoning run."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    trace_id: str
    context_id: str
    agent_id: str
    model_provider: str
    model_name: str
    iterations: int = Field(ge=0)
    tool_calls: list[ToolCallRef] = Field(default_factory=list)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    fallback_used: bool = False
    failure_code: str | None = None
    proposal_id: str | None = None
    timestamp: str
