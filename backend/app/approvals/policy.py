"""Deterministic Approval Policy Engine (Phase 4C §7)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.ai.contracts import DecisionProposal, ProposalSafetyStatus, ProposalValidationStatus
from app.approvals.models import ApprovalPolicy
from app.domain.enums import OperatingMode, RiskClass
from app.domain.spacecraft import SpacecraftState
from app.tools.registry import ToolRegistry


@dataclass(frozen=True)
class PolicyEvaluationResult:
    """Deterministic result of checking whether a proposal may be approved/executed."""

    allowed: bool
    reason: str
    risk_class: str


def is_expired(expires_at_iso: str, *, now_iso: str | None = None) -> bool:
    """Return True if ``expires_at_iso`` is at or before ``now_iso`` (UTC)."""
    exp = datetime.fromisoformat(expires_at_iso.replace("Z", "+00:00"))
    now = (
        datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        if now_iso
        else datetime.now(timezone.utc)
    )
    return now >= exp


class ApprovalPolicyEngine:
    """Fail-closed deterministic policy engine for human approval & execution."""

    def __init__(self, registry: ToolRegistry, policy: ApprovalPolicy | None = None) -> None:
        self._registry = registry
        self._policy = policy or ApprovalPolicy()

    def evaluate(
        self,
        *,
        proposal: DecisionProposal,
        state: SpacecraftState,
        actor_role: str,
        expires_at: str,
        now_iso: str | None = None,
    ) -> PolicyEvaluationResult:
        """Evaluate all deterministic approval prerequisites. Fails closed."""
        if is_expired(expires_at, now_iso=now_iso):
            return PolicyEvaluationResult(
                allowed=False, reason="approval request has expired", risk_class="UNKNOWN"
            )

        if actor_role not in {"OPERATOR", "ADMIN"}:
            return PolicyEvaluationResult(
                allowed=False,
                reason=f"role '{actor_role}' is not authorized to approve or execute",
                risk_class="UNKNOWN",
            )

        if self._policy.disallow_in_safe_mode and state.mode == OperatingMode.SAFE:
            return PolicyEvaluationResult(
                allowed=False,
                reason="spacecraft is in SAFE mode; operational actions are prohibited",
                risk_class="HIGH_RISK",
            )

        if proposal.refusal_reason:
            return PolicyEvaluationResult(
                allowed=False,
                reason=f"proposal has refusal_reason: {proposal.refusal_reason}",
                risk_class="UNKNOWN",
            )

        if not proposal.proposed_actions:
            return PolicyEvaluationResult(
                allowed=False,
                reason="proposal contains no proposed actions to authorize",
                risk_class="READ",
            )

        if self._policy.require_valid_safety_evaluation:
            if proposal.validation_status != ProposalValidationStatus.VALID:
                return PolicyEvaluationResult(
                    allowed=False,
                    reason=f"proposal validation_status is '{proposal.validation_status.value}', expected VALID",
                    risk_class="UNKNOWN",
                )
            if proposal.safety_status not in {
                ProposalSafetyStatus.PASSED,
                ProposalSafetyStatus.PENDING_HUMAN,
            }:
                return PolicyEvaluationResult(
                    allowed=False,
                    reason=f"proposal safety_status is '{proposal.safety_status.value}'",
                    risk_class="UNKNOWN",
                )

        highest_risk = RiskClass.READ
        for action in proposal.proposed_actions:
            if not self._registry.has(action.tool_name):
                return PolicyEvaluationResult(
                    allowed=False,
                    reason=f"unsupported or unknown tool '{action.tool_name}'",
                    risk_class="HIGH_RISK",
                )
            if action.tool_name not in self._policy.permitted_tools:
                return PolicyEvaluationResult(
                    allowed=False,
                    reason=f"tool '{action.tool_name}' is not permitted by approval policy",
                    risk_class="HIGH_RISK",
                )
            spec = self._registry.get(action.tool_name)
            if spec.risk_class.value not in self._policy.permitted_risk_classes:
                return PolicyEvaluationResult(
                    allowed=False,
                    reason=f"risk class '{spec.risk_class.value}' is not permitted for approval",
                    risk_class=spec.risk_class.value,
                )
            if ToolRegistry.risk_rank(spec.risk_class) > ToolRegistry.risk_rank(highest_risk):
                highest_risk = spec.risk_class

        return PolicyEvaluationResult(
            allowed=True,
            reason="all deterministic approval policy checks passed",
            risk_class=highest_risk.value,
        )
