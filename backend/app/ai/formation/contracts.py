"""Phase 5 Meta-Agent & Dynamic Team Formation contracts."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai.contracts import AiPermissionLevel


class TeamFormationStrategy(str, Enum):
    """Explicit team formation strategies (Phase 5 §9)."""

    MINIMAL = "MINIMAL"
    RISK_AWARE = "RISK_AWARE"
    INCIDENT_DRIVEN = "INCIDENT_DRIVEN"
    RESOURCE_CONSTRAINED = "RESOURCE_CONSTRAINED"
    FALLBACK = "FALLBACK"


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"
    SKIPPED_DEPENDENCY_FAILED = "SKIPPED_DEPENDENCY_FAILED"


class AgentDefinition(BaseModel):
    """Trusted, immutable agent definition in ControlledAgentRegistry (§4)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str
    name: str
    role: str
    description: str
    capabilities: list[str]
    supported_task_types: list[str]
    supported_subsystems: list[str]
    required_inputs: list[str]
    expected_outputs: list[str]
    tools: list[str]
    permissions: list[AiPermissionLevel]
    risk_ceiling: str = "READ"
    model_requirements: dict[str, Any] = Field(default_factory=dict)
    estimated_token_budget: int = Field(gt=0)
    estimated_latency_ms: float = Field(gt=0)
    estimated_compute_cost: float = Field(ge=0.0)
    dependencies: list[str] = Field(default_factory=list)
    activation_conditions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    enabled: bool = True
    version: str = "5.0.0"


class EpistemicRequirementItem(BaseModel):
    """Typed item separating FACT / INFERENCE / ASSUMPTION / REQUIREMENT (§7)."""

    model_config = ConfigDict(extra="forbid")

    category: str  # "FACT" | "INFERENCE" | "ASSUMPTION" | "REQUIREMENT"
    statement: str
    provenance_ref_id: str | None = None


class ResourceBudget(BaseModel):
    """Enforced orchestration resource limits (§17)."""

    model_config = ConfigDict(extra="forbid")

    max_agents: int = Field(default=8, gt=0)
    max_active_tasks: int = Field(default=16, gt=0)
    max_model_calls: int = Field(default=16, gt=0)
    max_tool_calls: int = Field(default=24, gt=0)
    max_tokens: int = Field(default=12000, gt=0)
    max_runtime_s: float = Field(default=30.0, gt=0.0)
    max_parallel_tasks: int = Field(default=4, gt=0)
    max_compute_cost: float = Field(default=100.0, gt=0.0)


class ResourceUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agents_used: int = 0
    tasks_executed: int = 0
    model_calls: int = 0
    tool_calls: int = 0
    tokens_used: int = 0
    runtime_ms: float = 0.0
    compute_cost: float = 0.0
    exhausted: bool = False
    exhaustion_reason: str | None = None


class IntelligenceRequirement(BaseModel):
    """Structured analysis of what intelligence is needed and why (§7)."""

    model_config = ConfigDict(extra="forbid")

    requirement_id: str
    mission_id: str
    mission_objective: str
    affected_subsystems: list[str] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)
    risk_level: str = "LOW"  # LOW | MEDIUM | HIGH | CRITICAL
    relevant_anomalies: list[str] = Field(default_factory=list)
    relevant_incidents: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    task_complexity: str = "STANDARD"
    operational_constraints: list[str] = Field(default_factory=list)
    communication_constraints: list[str] = Field(default_factory=list)
    resource_budget: ResourceBudget = Field(default_factory=ResourceBudget)
    confidence_requirement: float = Field(default=0.7, ge=0.0, le=1.0)
    epistemic_items: list[EpistemicRequirementItem] = Field(default_factory=list)
    provenance_refs: list[str] = Field(default_factory=list)


class ExcludedAgent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    reason: str


class FormationPlan(BaseModel):
    """Output of DynamicTeamFormationEngine (§8)."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str
    strategy: TeamFormationStrategy
    selected_agents: list[str] = Field(default_factory=list)
    excluded_agents: list[ExcludedAgent] = Field(default_factory=list)
    selection_rationale: str
    required_capabilities: list[str] = Field(default_factory=list)
    uncovered_capabilities: list[str] = Field(default_factory=list)
    estimated_tokens: int = 0
    estimated_latency_ms: float = 0.0
    estimated_compute_cost: float = 0.0
    team_risk: str = "LOW"
    formation_confidence: float = Field(ge=0.0, le=1.0)
    formation_warnings: list[str] = Field(default_factory=list)
    refused: bool = False
    refusal_reason: str | None = None


class TaskDefinition(BaseModel):
    """Structured task node in the TaskDependencyGraph (§11)."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    parent_task_id: str | None = None
    objective: str
    task_type: str
    assigned_agent_id: str
    required_capability: str
    dependencies: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    expected_output_schema: str = "SpecialistOutput"
    priority: int = Field(default=1, ge=1, le=10)
    risk_level: str = "LOW"
    timeout_s: float = Field(default=5.0, gt=0.0)
    token_budget: int = Field(default=1024, gt=0)
    max_retries: int = Field(default=0, ge=0, le=2)
    completion_conditions: list[str] = Field(default_factory=list)


class AgentHandoff(BaseModel):
    """Validated inter-agent evidence/task handoff (§14)."""

    model_config = ConfigDict(extra="forbid")

    handoff_id: str
    source_agent: str
    destination_agent: str
    task_id: str
    handoff_reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    required_inputs: dict[str, Any] = Field(default_factory=dict)
    expected_output: str = "SpecialistOutput"
    budget_allocation: int = Field(default=512, ge=0)
    trace_id: str


class SpecialistOutput(BaseModel):
    """Typed output produced by any specialist agent."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    task_id: str
    succeeded: bool
    summary: str
    facts: list[dict[str, Any]] = Field(default_factory=list)
    inferences: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    recommendations: list[dict[str, Any]] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    tools_called: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    tokens_used: int = 0
    latency_ms: float = 0.0
    error: str | None = None


class TaskExecutionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    assigned_agent_id: str
    status: TaskStatus
    dependencies: list[str] = Field(default_factory=list)
    attempts: int = 0
    output: SpecialistOutput | None = None
    error: str | None = None


class ConflictItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str
    agents_involved: list[str]
    descriptions: list[str]
    resolved: bool = False


class CriticReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rounds_run: int
    complete: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    challenged_assumptions: list[str] = Field(default_factory=list)


class VerificationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    structure_valid: bool
    evidence_refs_valid: bool
    tasks_completed: bool
    permissions_respected: bool
    constraints_respected: bool
    issues: list[str] = Field(default_factory=list)


class TeamResult(BaseModel):
    """Aggregated multi-agent output (§15)."""

    model_config = ConfigDict(extra="forbid")

    mission_id: str
    status: str  # "COMPLETED" | "INCOMPLETE" | "REFUSED" | "FAILED"
    successful_outputs: list[SpecialistOutput] = Field(default_factory=list)
    failed_outputs: list[TaskExecutionRecord] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    conflicts: list[ConflictItem] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    recommendations: list[dict[str, Any]] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    resource_usage: ResourceUsage = Field(default_factory=ResourceUsage)
    critic_report: CriticReport | None = None
    verification_report: VerificationReport | None = None


class TeamRevisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_number: int
    reason: str
    added_capabilities: list[str]
    added_agents: list[str]
    added_tasks: list[str]


class OrchestrationRunTrace(BaseModel):
    """Complete reproducible trace for one Meta-Agent + Multi-Agent run (§20)."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    trace_id: str
    mission_id: str
    spacecraft_id: str
    context_id: str
    requirements: IntelligenceRequirement
    formation_plan: FormationPlan
    tasks: list[TaskDefinition] = Field(default_factory=list)
    task_records: list[TaskExecutionRecord] = Field(default_factory=list)
    parallel_groups: list[list[str]] = Field(default_factory=list)
    execution_order: list[str] = Field(default_factory=list)
    handoffs: list[AgentHandoff] = Field(default_factory=list)
    revisions: list[TeamRevisionRecord] = Field(default_factory=list)
    model_assignments: dict[str, Any] = Field(default_factory=dict)
    model_traces: list[dict[str, Any]] = Field(default_factory=list)
    team_result: TeamResult
    proposal_id: str | None = None
    timestamp: str
