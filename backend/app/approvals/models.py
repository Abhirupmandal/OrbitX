"""Phase 4C Human-in-the-Loop Approval domain models & immutable proposal hashing."""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai.contracts import DecisionProposal


class ConflictError(Exception):
    """Raised on invalid approval state transition or concurrent consumption."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


class ApprovalStatus(str, Enum):
    """Explicit approval request lifecycle states (§4)."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    EXECUTING = "EXECUTING"
    EXECUTED = "EXECUTED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    SAFETY_REJECTED = "SAFETY_REJECTED"


class DecisionKind(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


#: Explicit state-machine transition table; invalid transitions fail closed.
VALID_APPROVAL_TRANSITIONS: dict[ApprovalStatus, frozenset[ApprovalStatus]] = {
    ApprovalStatus.PENDING: frozenset(
        {
            ApprovalStatus.APPROVED,
            ApprovalStatus.REJECTED,
            ApprovalStatus.EXPIRED,
            ApprovalStatus.REVOKED,
            ApprovalStatus.SAFETY_REJECTED,
        }
    ),
    ApprovalStatus.APPROVED: frozenset(
        {
            ApprovalStatus.EXECUTING,
            ApprovalStatus.EXPIRED,
            ApprovalStatus.REVOKED,
            ApprovalStatus.SAFETY_REJECTED,
        }
    ),
    ApprovalStatus.EXECUTING: frozenset(
        {
            ApprovalStatus.EXECUTED,
            ApprovalStatus.EXECUTION_FAILED,
            ApprovalStatus.SAFETY_REJECTED,
        }
    ),
    ApprovalStatus.REJECTED: frozenset(),
    ApprovalStatus.EXPIRED: frozenset(),
    ApprovalStatus.REVOKED: frozenset(),
    ApprovalStatus.EXECUTED: frozenset(),
    ApprovalStatus.EXECUTION_FAILED: frozenset(),
    ApprovalStatus.SAFETY_REJECTED: frozenset(),
}


def compute_proposal_hash(proposal: DecisionProposal) -> str:
    """Compute canonical SHA-256 fingerprint binding identity, content, actions, and safety refs."""
    canonical = {
        "proposal_id": proposal.proposal_id,
        "proposal_version": proposal.proposal_version,
        "mission_id": proposal.mission_id,
        "agent_id": proposal.agent_id,
        "objective": proposal.objective,
        "proposed_actions": [
            {
                "proposal_ref_id": a.proposal_ref_id,
                "spacecraft_id": a.spacecraft_id,
                "tool_name": a.tool_name,
                "parameters": a.parameters,
                "expected_effects": a.expected_effects,
            }
            for a in proposal.proposed_actions
        ],
        "gate_evaluations": [
            {
                "proposal_ref_id": g.proposal_ref_id,
                "tool_name": g.tool_name,
                "decision": g.decision,
                "simulation_id": g.simulation_id,
            }
            for g in proposal.gate_evaluations
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ApprovalPolicy(BaseModel):
    """Deterministic policy parameters governing an approval request."""

    model_config = ConfigDict(extra="forbid")

    permitted_tools: list[str] = Field(default_factory=lambda: ["point_spacecraft", "capture_image"])
    permitted_risk_classes: list[str] = Field(default_factory=lambda: ["READ", "STATE_CHANGING"])
    required_role: str = "OPERATOR"
    require_valid_safety_evaluation: bool = True
    disallow_in_safe_mode: bool = True


class ApprovalRequest(BaseModel):
    """Immutable-bound approval request for one DecisionProposal (§4)."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str
    proposal_id: str
    proposal_version: int = 1
    proposal_hash: str
    mission_id: str
    spacecraft_id: str
    requester_id: str
    created_at: str
    expires_at: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    required_role: str = "OPERATOR"
    safety_evaluation_ref: str | None = None
    trace_id: str
    idempotency_key: str | None = None
    state_version_at_approval: int | None = None
    battery_soc_at_approval: float | None = None
    operational_mode_at_approval: str | None = None
    execution_idempotency_key: str | None = None
    execution_result: dict[str, Any] | None = None
    failure_reason: str | None = None


class ApprovalDecision(BaseModel):
    """Auditable human decision bound to an exact proposal hash."""

    model_config = ConfigDict(extra="forbid")

    decision_id: str
    approval_id: str
    actor_id: str
    actor_role: str
    decision: DecisionKind
    timestamp: str
    comment: str | None = None
    proposal_hash_at_decision: str
    reason: str = ""


class ApprovalAuditRecord(BaseModel):
    """Append-only audit record for approval & execution lifecycle transitions."""

    model_config = ConfigDict(extra="forbid")

    audit_id: str
    approval_id: str
    proposal_id: str
    event_type: str
    actor_id: str
    actor_role: str
    from_status: str | None = None
    to_status: str
    proposal_hash: str
    detail: dict[str, Any] = Field(default_factory=dict)
    timestamp: str


class ExecutionAuthorization(BaseModel):
    """Server-side authorization record passed to ExecutionGate after Stage B checks."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str
    decision_id: str
    actor_id: str
    actor_role: str
    proposal_id: str
    proposal_hash: str
    authorized_at: str
