"""CriticAgent & VerificationAgent (Phase 5 §16 — bounded advisory review)."""
from __future__ import annotations

from app.ai.contracts import AiContext, DecisionProposal
from app.ai.formation.contracts import (
    ConflictItem,
    CriticReport,
    TeamResult,
    VerificationReport,
)
from app.ai.formation.registry import ControlledAgentRegistry


class CriticAgent:
    """Checks reasoning completeness, contradictions, unsupported claims, and missing evidence."""

    def __init__(self, max_rounds: int = 2) -> None:
        self.max_rounds = max(1, max_rounds)

    def review(
        self,
        *,
        team_result: TeamResult,
        context: AiContext,
    ) -> tuple[CriticReport, list[ConflictItem]]:
        unsupported: list[str] = []
        contradictions: list[str] = []
        missing_evidence: list[str] = []
        challenged_assumptions: list[str] = []
        conflicts: list[ConflictItem] = []

        known_refs = context.provenance.ref_ids()
        for out in team_result.successful_outputs:
            known_refs.update(out.evidence_refs)
            if not out.evidence_refs:
                missing_evidence.append(f"{out.agent_id}: produced output without evidence_refs")
            for a in out.assumptions:
                challenged_assumptions.append(f"{out.agent_id}: {a}")

        # Detect conflicting feasibility recommendations across specialists
        feasible_agents: list[str] = []
        infeasible_agents: list[str] = []
        for out in team_result.successful_outputs:
            for rec in out.recommendations:
                if rec.get("feasible") is True or rec.get("safe_to_propose") is True:
                    feasible_agents.append(out.agent_id)
                elif rec.get("feasible") is False or rec.get("safe_to_propose") is False:
                    infeasible_agents.append(out.agent_id)

        if feasible_agents and infeasible_agents:
            desc = (
                f"Feasible reported by {sorted(set(feasible_agents))}, "
                f"but blockers reported by {sorted(set(infeasible_agents))}."
            )
            contradictions.append(desc)
            conflicts.append(
                ConflictItem(
                    topic="action_feasibility",
                    agents_involved=sorted(set(feasible_agents + infeasible_agents)),
                    descriptions=[desc],
                    resolved=False,
                )
            )

        if team_result.failed_outputs:
            missing_evidence.append(
                f"{len(team_result.failed_outputs)} task(s) did not complete successfully."
            )

        complete = not unsupported and not missing_evidence and not team_result.failed_outputs
        report = CriticReport(
            rounds_run=1,
            complete=complete,
            unsupported_claims=unsupported,
            contradictions=contradictions,
            missing_evidence=missing_evidence,
            challenged_assumptions=challenged_assumptions,
        )
        return report, conflicts


class VerificationAgent:
    """Verifies proposal structure, evidence refs, task completion, and permission boundaries."""

    def verify(
        self,
        *,
        team_result: TeamResult,
        proposal: DecisionProposal,
        context: AiContext,
        registry: ControlledAgentRegistry,
    ) -> VerificationReport:
        issues: list[str] = []
        known_refs = set(context.provenance.ref_ids())
        known_refs.update(team_result.evidence_refs)

        evidence_valid = True
        for ev in proposal.evidence:
            if ev.provenance_ref_id not in known_refs:
                evidence_valid = False
                issues.append(f"dangling provenance_ref_id '{ev.provenance_ref_id}'")

        permissions_ok = True
        for out in team_result.successful_outputs:
            agent_def = registry.get(out.agent_id)
            if agent_def is None:
                permissions_ok = False
                issues.append(f"unregistered agent '{out.agent_id}'")
                continue
            if agent_def.risk_ceiling != "READ":
                permissions_ok = False
                issues.append(f"agent '{out.agent_id}' risk_ceiling != READ")
            for tool in out.tools_called:
                if tool not in agent_def.tools or tool == "execute_action":
                    permissions_ok = False
                    issues.append(f"agent '{out.agent_id}' called unauthorized tool '{tool}'")

        tasks_completed = len(team_result.failed_outputs) == 0 and team_result.status == "COMPLETED"
        structure_valid = bool(proposal.proposal_id and proposal.situation_summary)
        constraints_ok = proposal.requires_human_approval is True

        passed = (
            structure_valid
            and evidence_valid
            and tasks_completed
            and permissions_ok
            and constraints_ok
        )
        return VerificationReport(
            passed=passed,
            structure_valid=structure_valid,
            evidence_refs_valid=evidence_valid,
            tasks_completed=tasks_completed,
            permissions_respected=permissions_ok,
            constraints_respected=constraints_ok,
            issues=issues,
        )
