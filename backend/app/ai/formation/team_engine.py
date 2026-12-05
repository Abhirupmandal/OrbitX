"""Dynamic Team Formation Engine (Phase 5 §8–10)."""
from __future__ import annotations

from app.ai.contracts import AiContext
from app.ai.formation.contracts import (
    AgentDefinition,
    ExcludedAgent,
    FormationPlan,
    IntelligenceRequirement,
    ResourceBudget,
    TeamFormationStrategy,
)
from app.ai.formation.registry import ControlledAgentRegistry
from app.platform.ids import new_ulid

_CRITIC_VERIFICATION_IDS = frozenset({"agent.critic", "agent.verification"})


class DynamicTeamFormationEngine:
    """Selects and validates a bounded specialist team from ControlledAgentRegistry."""

    def __init__(self, registry: ControlledAgentRegistry) -> None:
        self._registry = registry

    def choose_strategy(
        self,
        req: IntelligenceRequirement,
        *,
        requested_strategy: TeamFormationStrategy | None = None,
    ) -> TeamFormationStrategy:
        if requested_strategy is not None:
            return requested_strategy
        if req.relevant_incidents or req.relevant_anomalies:
            return TeamFormationStrategy.INCIDENT_DRIVEN
        if req.risk_level in {"HIGH", "CRITICAL"}:
            return TeamFormationStrategy.RISK_AWARE
        if req.resource_budget.max_agents <= 3 or req.resource_budget.max_tokens <= 2000:
            return TeamFormationStrategy.RESOURCE_CONSTRAINED
        return TeamFormationStrategy.MINIMAL

    def form_team(
        self,
        *,
        requirement: IntelligenceRequirement,
        context: AiContext,
        budget: ResourceBudget | None = None,
        strategy: TeamFormationStrategy | None = None,
    ) -> FormationPlan:
        res_budget = budget or requirement.resource_budget
        chosen = self.choose_strategy(requirement, requested_strategy=strategy)
        plan_id = new_ulid()

        if chosen == TeamFormationStrategy.FALLBACK:
            return self._fallback_plan(plan_id, requirement, res_budget)

        req_caps = list(requirement.required_capabilities)
        if chosen == TeamFormationStrategy.RISK_AWARE and "safety_review" not in req_caps:
            req_caps.append("safety_review")

        selected: list[AgentDefinition] = []
        selected_ids: set[str] = set()
        excluded: list[ExcludedAgent] = []
        uncovered: list[str] = []
        warnings: list[str] = []

        # Track estimated budget usage
        est_tokens = 0
        est_latency = 0.0
        est_cost = 0.0

        # Ensure MissionReasoningAgent is considered for proposal synthesis
        for cap in req_caps:
            if any(cap in a.capabilities for a in selected):
                continue
            candidates = self._registry.by_capability(cap, enabled_only=True)
            # Exclude Critic/Verification from specialist formation (they run post-aggregation)
            candidates = [c for c in candidates if c.agent_id not in _CRITIC_VERIFICATION_IDS]
            if not candidates:
                uncovered.append(cap)
                continue

            # Deterministic ranking: prefer lowest token/latency cost in RESOURCE_CONSTRAINED/MINIMAL
            candidates.sort(key=lambda a: (a.estimated_token_budget, a.estimated_latency_ms, a.agent_id))
            pick = candidates[0]

            if len(selected) >= res_budget.max_agents:
                warnings.append(f"max_agents={res_budget.max_agents} reached; '{cap}' deferred")
                uncovered.append(cap)
                continue
            if est_tokens + pick.estimated_token_budget > res_budget.max_tokens:
                warnings.append(f"max_tokens={res_budget.max_tokens} reached; '{pick.agent_id}' excluded")
                excluded.append(ExcludedAgent(agent_id=pick.agent_id, reason="exceeds_token_budget"))
                uncovered.append(cap)
                continue
            if est_cost + pick.estimated_compute_cost > res_budget.max_compute_cost:
                warnings.append(f"max_compute_cost reached; '{pick.agent_id}' excluded")
                excluded.append(ExcludedAgent(agent_id=pick.agent_id, reason="exceeds_compute_budget"))
                uncovered.append(cap)
                continue

            if pick.agent_id not in selected_ids:
                selected.append(pick)
                selected_ids.add(pick.agent_id)
                est_tokens += pick.estimated_token_budget
                est_latency = max(est_latency, pick.estimated_latency_ms)
                est_cost += pick.estimated_compute_cost

        # Record excluded agents with explicit reasons
        for agent_def in self._registry.all(enabled_only=False):
            if agent_def.agent_id in selected_ids or agent_def.agent_id in _CRITIC_VERIFICATION_IDS:
                continue
            if any(e.agent_id == agent_def.agent_id for e in excluded):
                continue
            if not agent_def.enabled:
                excluded.append(ExcludedAgent(agent_id=agent_def.agent_id, reason="agent_disabled"))
            else:
                excluded.append(
                    ExcludedAgent(agent_id=agent_def.agent_id, reason="capability_not_required")
                )

        # Safety refusal check: if critical capabilities uncovered or no agents selected
        refused = False
        refusal_reason: str | None = None
        if not selected_ids or ("mission_analysis" in req_caps and "agent.mission_reasoning" not in selected_ids):
            refused = True
            refusal_reason = "INSUFFICIENT_RESOURCES_OR_CAPABILITIES: cannot form minimum viable team"
        elif uncovered and chosen != TeamFormationStrategy.RESOURCE_CONSTRAINED:
            refused = True
            refusal_reason = f"UNCOVERED_CAPABILITIES: {uncovered}"

        conf = 0.0 if refused else max(0.5, 0.92 - 0.08 * len(uncovered))
        rationale = (
            f"Strategy={chosen.value}; risk={requirement.risk_level}; "
            f"selected {len(selected)} agents covering {len(req_caps) - len(uncovered)}/{len(req_caps)} capabilities."
        )

        return FormationPlan(
            plan_id=plan_id,
            strategy=chosen,
            selected_agents=[a.agent_id for a in selected],
            excluded_agents=excluded,
            selection_rationale=rationale,
            required_capabilities=req_caps,
            uncovered_capabilities=uncovered,
            estimated_tokens=est_tokens,
            estimated_latency_ms=round(est_latency, 2),
            estimated_compute_cost=round(est_cost, 3),
            team_risk=requirement.risk_level,
            formation_confidence=round(conf, 3),
            formation_warnings=warnings,
            refused=refused,
            refusal_reason=refusal_reason,
        )

    def _fallback_plan(
        self,
        plan_id: str,
        requirement: IntelligenceRequirement,
        budget: ResourceBudget,
    ) -> FormationPlan:
        fallback_ids = ["agent.power_analysis", "agent.mission_reasoning"]
        selected = [self._registry.get(aid) for aid in fallback_ids]
        valid = [a for a in selected if a is not None and a.enabled]
        est_tokens = sum(a.estimated_token_budget for a in valid)
        if len(valid) < len(fallback_ids) or est_tokens > budget.max_tokens or len(valid) > budget.max_agents:
            return FormationPlan(
                plan_id=plan_id,
                strategy=TeamFormationStrategy.FALLBACK,
                selection_rationale="Fallback team refused due to disabled agents or insufficient budget.",
                required_capabilities=requirement.required_capabilities,
                uncovered_capabilities=requirement.required_capabilities,
                team_risk=requirement.risk_level,
                formation_confidence=0.0,
                refused=True,
                refusal_reason="FALLBACK_TEAM_UNAVAILABLE",
            )
        excluded = [
            ExcludedAgent(agent_id=a.agent_id, reason="excluded_in_fallback_strategy")
            for a in self._registry.all()
            if a.agent_id not in {v.agent_id for v in valid} and a.agent_id not in _CRITIC_VERIFICATION_IDS
        ]
        return FormationPlan(
            plan_id=plan_id,
            strategy=TeamFormationStrategy.FALLBACK,
            selected_agents=[v.agent_id for v in valid],
            excluded_agents=excluded,
            selection_rationale="Deterministic predefined fallback team.",
            required_capabilities=["power_analysis", "mission_analysis"],
            uncovered_capabilities=[],
            estimated_tokens=est_tokens,
            estimated_latency_ms=max(v.estimated_latency_ms for v in valid),
            estimated_compute_cost=sum(v.estimated_compute_cost for v in valid),
            team_risk=requirement.risk_level,
            formation_confidence=0.75,
            refused=False,
        )


def validate_capability_coverage(
    *,
    plan: FormationPlan,
    requirement: IntelligenceRequirement,
    registry: ControlledAgentRegistry,
    budget: ResourceBudget,
) -> tuple[bool, list[str]]:
    """Deterministically verify capability coverage, permissions, and resource limits (§3)."""
    issues: list[str] = []
    if plan.refused:
        issues.append(f"formation refused: {plan.refusal_reason or 'unspecified'}")
        return False, issues

    if len(plan.selected_agents) > budget.max_agents:
        issues.append(f"selected_agents={len(plan.selected_agents)} > max_agents={budget.max_agents}")
    if plan.estimated_tokens > budget.max_tokens:
        issues.append(f"estimated_tokens={plan.estimated_tokens} > max_tokens={budget.max_tokens}")
    if plan.estimated_compute_cost > budget.max_compute_cost:
        issues.append(
            f"estimated_compute_cost={plan.estimated_compute_cost} > max_compute_cost={budget.max_compute_cost}"
        )

    covered: set[str] = set()
    for aid in plan.selected_agents:
        defn = registry.get(aid)
        if defn is None or not defn.enabled:
            issues.append(f"selected agent '{aid}' missing or disabled")
            continue
        if defn.risk_ceiling != "READ":
            issues.append(f"agent '{aid}' exceeds READ risk ceiling")
        covered.update(defn.capabilities)

    for cap in requirement.required_capabilities:
        if cap not in covered:
            issues.append(f"mandatory capability '{cap}' uncovered")

    return len(issues) == 0, issues
