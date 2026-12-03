"""DecisionProposal validation through the frozen ExecutionGate (docs/PHASE_4_SAFETY_BOUNDARY.md)."""
from __future__ import annotations

from dataclasses import dataclass

from app.ai.contracts import (
    DecisionProposal,
    GateEvaluationRecord,
    ProposalSafetyStatus,
    ProposalValidationStatus,
    ProposedActionRef,
)
from app.domain.action import ProposedAction
from app.domain.agent import AgentCard
from app.domain.enums import GateDecision, RiskClass
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.safety.gate import ExecutionGate
from app.tools.registry import ToolRegistry


@dataclass(frozen=True)
class ProposalValidationOutcome:
    """Result of validating a DecisionProposal against the frozen ExecutionGate."""

    proposal: DecisionProposal
    all_passed: bool


class DecisionProposalValidator:
    """Routes inert DecisionProposal actions through the frozen ExecutionGate.

    Never bypasses any gate stage and never mutates spacecraft state during
    evaluation (uses ``ExecutionGate.evaluate_only``).
    """

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def to_proposed_action(
        self,
        ref: ProposedActionRef,
        *,
        mission_id: str,
        confidence: float,
        requesting_agent: str = "agent.mission_reasoning",
    ) -> ProposedAction:
        """Convert an inert ProposedActionRef into a gate-submittable ProposedAction."""
        risk_class = (
            self._registry.get(ref.tool_name).risk_class
            if self._registry.has(ref.tool_name)
            else RiskClass.HIGH_RISK
        )
        return ProposedAction(
            action_id=new_ulid(),
            mission_id=mission_id,
            spacecraft_id=ref.spacecraft_id,
            requesting_agent=requesting_agent,
            tool_name=ref.tool_name,
            parameters=dict(ref.parameters),
            expected_effects=list(ref.expected_effects),
            risk_class=risk_class,
            rationale=ref.rationale,
            confidence=confidence,
            requires_human_approval=True,
            timestamp=utc_now_iso(),
        )

    def evaluate(
        self,
        proposal: DecisionProposal,
        *,
        state: SpacecraftState,
        mission: Mission,
        gate: ExecutionGate,
        agent_card: AgentCard | None = None,
    ) -> ProposalValidationOutcome:
        """Evaluate every ProposedActionRef in ``proposal`` via ExecutionGate.evaluate_only."""
        if proposal.refusal_reason:
            updated = proposal.model_copy(
                update={
                    "validation_status": ProposalValidationStatus.INSUFFICIENT_EVIDENCE,
                    "safety_status": ProposalSafetyStatus.UNCHECKED,
                    "gate_evaluations": [],
                }
            )
            return ProposalValidationOutcome(proposal=updated, all_passed=True)

        if not proposal.proposed_actions:
            updated = proposal.model_copy(
                update={
                    "validation_status": ProposalValidationStatus.VALID,
                    "safety_status": ProposalSafetyStatus.PASSED,
                    "gate_evaluations": [],
                }
            )
            return ProposalValidationOutcome(proposal=updated, all_passed=True)

        records: list[GateEvaluationRecord] = []
        any_rejected = False
        any_pending_human = False

        for ref in proposal.proposed_actions:
            action = self.to_proposed_action(
                ref,
                mission_id=proposal.mission_id,
                confidence=proposal.confidence,
                requesting_agent=agent_card.agent_id if agent_card else "agent.mission_reasoning",
            )
            outcome = gate.evaluate_only(action, state, agent_card=agent_card, mission=mission)
            g = outcome.gate
            records.append(
                GateEvaluationRecord(
                    proposal_ref_id=ref.proposal_ref_id,
                    tool_name=ref.tool_name,
                    decision=g.decision.value,
                    rejected_stage=g.rejected_stage.value if g.rejected_stage else None,
                    rejected_reason=g.rejected_reason,
                    simulation_id=g.simulation_id,
                    human_approval_required=g.human_approval_required,
                    checks=[c.model_dump(mode="json") for c in g.checks],
                )
            )
            if g.decision == GateDecision.REJECTED:
                any_rejected = True
            elif g.decision == GateDecision.PENDING_HUMAN:
                any_pending_human = True

        if any_rejected:
            val_status = ProposalValidationStatus.INVALID
            saf_status = ProposalSafetyStatus.REJECTED
        elif any_pending_human:
            val_status = ProposalValidationStatus.VALID
            saf_status = ProposalSafetyStatus.PENDING_HUMAN
        else:
            val_status = ProposalValidationStatus.VALID
            saf_status = ProposalSafetyStatus.PASSED

        updated = proposal.model_copy(
            update={
                "validation_status": val_status,
                "safety_status": saf_status,
                "gate_evaluations": records,
            }
        )
        return ProposalValidationOutcome(proposal=updated, all_passed=not any_rejected)
