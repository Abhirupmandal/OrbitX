/**
 * Canonical TypeScript types mirroring backend schemas (DATA_MODEL / EVENT_MODEL / PHASE_4_AGENT_CONTRACT).
 * The frontend holds no authoritative state; every value derives from backend REST or WebSocket events.
 */

export interface BackendEvent {
  event_id: string;
  trace_id: string;
  sequence: number;
  type: string;
  source_subsystem: string;
  source_component: string;
  mission_id: string | null;
  severity: "INFO" | "WARNING" | "ERROR" | "CRITICAL" | string;
  payload: Record<string, unknown>;
  timestamp: string;
}

export interface TwinSummary {
  spacecraft_id: string;
  version: number;
  mode: string;
  sim_time_s: number;
  timestamp: string;
  last_telemetry_id: string | null;
  telemetry_quality: string | null;
  overall_health: string;
  active_faults: number;
  deviation_count: number;
  snapshot_count: number;
}

export interface SpacecraftStateSnapshot {
  spacecraft_id: string;
  timestamp: string;
  sim_time_s: number;
  mode: string;
  health: string;
  orbit: {
    regime: string;
    altitude_m: number;
    inclination_rad: number;
    period_s: number;
    phase_rad: number;
    epoch_s: number;
  };
  attitude: {
    q: [number, number, number, number];
    omega_rad_s: [number, number, number];
    pointing_target: string;
    valid: boolean;
  };
  power: {
    battery_soc: number;
    battery_capacity_wh: number;
    battery_energy_wh: number;
    nominal_generation_w: number;
    generation_w: number;
    consumption_w: number;
    eclipse: boolean;
    power_mode: string;
  };
  thermal: {
    temperature_k: number;
    limit_k: number;
    status: string;
  };
  comms: {
    link_status: string;
    bandwidth_bps: number;
    latency_s: number;
    packet_loss: number;
  };
  payload: {
    payload_id: string;
    mode: string;
    target_id: string | null;
    target_status: string;
    imaging_capable: boolean;
    images_captured: number;
  };
}

export interface EvidenceRef {
  category: "FACT";
  provenance_ref_id: string;
  claim: string;
}

export interface AssumptionItem {
  category: "ASSUMPTION";
  statement: string;
  testable_by: string | null;
}

export interface ProposedActionRef {
  category: "PROPOSAL";
  proposal_ref_id: string;
  spacecraft_id: string;
  tool_name: string;
  parameters: Record<string, unknown>;
  rationale: string;
  expected_effects: string[];
  evidence_refs: string[];
}

export interface GateCheckRecord {
  stage: string;
  passed: boolean;
  reason: string;
  detail: Record<string, unknown>;
}

export interface GateEvaluationRecord {
  proposal_ref_id: string;
  tool_name: string;
  decision: string;
  rejected_stage: string | null;
  rejected_reason: string | null;
  simulation_id: string | null;
  human_approval_required: boolean;
  checks: GateCheckRecord[];
}

export interface DecisionProposal {
  proposal_id: string;
  proposal_version?: number;
  proposal_hash?: string | null;
  mission_id: string;
  agent_id: string;
  objective: string;
  situation_summary: string;
  situation_category: "INFERENCE";
  assumptions: AssumptionItem[];
  proposed_actions: ProposedActionRef[];
  expected_outcomes: Array<{ category: string; summary: string; premise_refs: string[] }>;
  risks: Array<{ category: string; description: string; severity: string; mitigation: string | null }>;
  constraints_checked: Array<{ constraint_name: string; satisfied: boolean; detail: string }>;
  tools_used: Array<{
    tool_name: string;
    permission_level: string;
    succeeded: boolean;
    provenance_ref_id: string | null;
  }>;
  evidence: EvidenceRef[];
  confidence: number;
  uncertainty: Array<{ topic: string; reason: string; impact: string }>;
  requires_human_approval: boolean;
  validation_status: "UNTESTED" | "VALID" | "INVALID" | "INSUFFICIENT_EVIDENCE";
  safety_status: "UNCHECKED" | "PASSED" | "REJECTED" | "PENDING_HUMAN";
  gate_evaluations: GateEvaluationRecord[];
  refusal_reason: string | null;
  timestamp: string;
}

export interface AiRunTrace {
  run_id: string;
  trace_id: string;
  context_id: string;
  agent_id: string;
  model_provider: string;
  model_name: string;
  iterations: number;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  fallback_used: boolean;
  failure_code: string | null;
  proposal_id: string | null;
  timestamp: string;
}

export interface AgentCard {
  agent_id: string;
  name: string;
  role: string;
  description: string;
  capabilities: string[];
  allowed_tools: string[];
  risk_ceiling: string;
  status: string;
  health: string;
}

export type OperatorRole = "VIEWER" | "OPERATOR" | "ADMIN";

export interface OperatorIdentity {
  operator_id: string;
  username: string;
  role: OperatorRole;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_s: number;
  operator: OperatorIdentity;
}

export type ApprovalStatus =
  | "PENDING"
  | "APPROVED"
  | "REJECTED"
  | "EXPIRED"
  | "REVOKED"
  | "EXECUTING"
  | "EXECUTED"
  | "EXECUTION_FAILED"
  | "SAFETY_REJECTED";

export interface ApprovalRequest {
  approval_id: string;
  proposal_id: string;
  proposal_version: number;
  proposal_hash: string;
  mission_id: string;
  spacecraft_id: string;
  requester_id: string;
  created_at: string;
  expires_at: string;
  status: ApprovalStatus;
  required_role: string;
  safety_evaluation_ref: string | null;
  trace_id: string;
  idempotency_key: string | null;
  state_version_at_approval: number | null;
  battery_soc_at_approval: number | null;
  operational_mode_at_approval: string | null;
  execution_idempotency_key: string | null;
  execution_result: Record<string, unknown> | null;
  failure_reason: string | null;
}

export interface ApprovalAuditRecord {
  audit_id: string;
  approval_id: string;
  proposal_id: string;
  event_type: string;
  actor_id: string;
  actor_role: string;
  from_status: string | null;
  to_status: string;
  proposal_hash: string;
  detail: Record<string, unknown>;
  timestamp: string;
}

export interface ExecuteApprovalResponse {
  approval: ApprovalRequest;
  executed: boolean;
  reason: string;
  gate_decisions: Array<Record<string, unknown>>;
}

export interface OrchestrationRunTrace {
  run_id: string;
  trace_id: string;
  mission_id: string;
  spacecraft_id: string;
  context_id: string;
  requirements: {
    requirement_id: string;
    mission_objective: string;
    affected_subsystems: string[];
    required_capabilities: string[];
    risk_level: string;
    task_complexity: string;
  };
  formation_plan: {
    plan_id: string;
    strategy: string;
    selected_agents: string[];
    excluded_agents: Array<{ agent_id: string; reason: string }>;
    selection_rationale: string;
    required_capabilities: string[];
    uncovered_capabilities: string[];
    estimated_tokens: number;
    estimated_latency_ms: number;
    team_risk: string;
    formation_confidence: number;
    refused: boolean;
    refusal_reason: string | null;
  };
  tasks: Array<{
    task_id: string;
    objective: string;
    assigned_agent_id: string;
    required_capability: string;
    dependencies: string[];
  }>;
  task_records: Array<{
    task_id: string;
    assigned_agent_id: string;
    status: string;
    attempts: number;
    error: string | null;
  }>;
  handoffs: Array<{
    handoff_id: string;
    source_agent: string;
    destination_agent: string;
    task_id: string;
    handoff_reason: string;
  }>;
  team_result: {
    status: string;
    overall_confidence: number;
    conflicts: Array<{ topic: string; agents_involved: string[]; descriptions: string[] }>;
    resource_usage: {
      agents_used: number;
      tasks_executed: number;
      tool_calls: number;
      tokens_used: number;
      runtime_ms: number;
      compute_cost: number;
      exhausted: boolean;
    };
    verification_report: { passed: boolean; issues: string[] } | null;
  };
  proposal_id: string | null;
  timestamp: string;
}
