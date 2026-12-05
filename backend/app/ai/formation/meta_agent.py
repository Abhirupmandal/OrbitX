"""Meta-Agent: requirement analysis, team formation, task decomposition, and adaptive revision (§6, §11, §18)."""
from __future__ import annotations

from app.ai.contracts import AiContext
from app.ai.formation.contracts import (
    FormationPlan,
    IntelligenceRequirement,
    ResourceBudget,
    TaskDefinition,
    TeamFormationStrategy,
    TeamRevisionRecord,
)
from app.ai.formation.registry import ControlledAgentRegistry
from app.ai.formation.requirements import IntelligenceRequirementAnalyzer
from app.ai.formation.team_engine import DynamicTeamFormationEngine
from app.ai.routing import (
    AdaptiveModelRouter,
    HardwareBudget,
    ModelRegistry,
    RoutingDecision,
    RoutingRequest,
    RoutingStrategy,
)


class MetaAgent:
    """Self-organizing orchestrator intelligence (authority level 6; zero execution authority)."""

    max_revisions: int = 2

    def __init__(self, registry: ControlledAgentRegistry | None = None) -> None:
        self.registry = registry or ControlledAgentRegistry()
        self.analyzer = IntelligenceRequirementAnalyzer()
        self.formation_engine = DynamicTeamFormationEngine(self.registry)

    def analyze_requirements(
        self,
        context: AiContext,
        *,
        budget: ResourceBudget | None = None,
    ) -> IntelligenceRequirement:
        return self.analyzer.analyze(context, budget=budget)

    def form_team(
        self,
        *,
        requirement: IntelligenceRequirement,
        context: AiContext,
        budget: ResourceBudget | None = None,
        strategy: TeamFormationStrategy | None = None,
    ) -> FormationPlan:
        return self.formation_engine.form_team(
            requirement=requirement,
            context=context,
            budget=budget,
            strategy=strategy,
        )

    def decompose_tasks(
        self,
        *,
        plan: FormationPlan,
        requirement: IntelligenceRequirement,
    ) -> list[TaskDefinition]:
        """Decompose a validated FormationPlan into a DAG of TaskDefinitions."""
        if plan.refused:
            return []

        tasks: list[TaskDefinition] = []
        specialist_task_ids: list[str] = []

        # 1. Parallel specialist analysis tasks
        for idx, agent_id in enumerate(plan.selected_agents):
            if agent_id == "agent.mission_reasoning":
                continue
            agent_def = self.registry.get(agent_id)
            if agent_def is None:
                continue
            tid = f"task-{idx + 1}-{agent_id.split('.')[-1]}"
            specialist_task_ids.append(tid)
            tasks.append(
                TaskDefinition(
                    task_id=tid,
                    objective=f"{agent_def.name}: analyze {requirement.mission_objective}",
                    task_type=agent_def.supported_task_types[0] if agent_def.supported_task_types else "analysis",
                    assigned_agent_id=agent_id,
                    required_capability=agent_def.capabilities[0],
                    dependencies=[],
                    required_evidence=list(requirement.required_evidence[:3]),
                    priority=2 if "safety" in agent_id or "fault" in agent_id else 3,
                    risk_level=requirement.risk_level,
                    token_budget=agent_def.estimated_token_budget,
                    completion_conditions=[f"{agent_id} produces evidence-backed SpecialistOutput"],
                )
            )

        # 2. Synthesis & proposal task (depends on all specialist tasks)
        if "agent.mission_reasoning" in plan.selected_agents:
            mr_def = self.registry.get("agent.mission_reasoning")
            assert mr_def is not None
            tasks.append(
                TaskDefinition(
                    task_id="task-synthesis-mission-reasoning",
                    objective=f"Synthesize specialist evidence for: {requirement.mission_objective}",
                    task_type="mission_synthesis",
                    assigned_agent_id="agent.mission_reasoning",
                    required_capability="mission_analysis",
                    dependencies=list(specialist_task_ids),
                    required_evidence=list(requirement.required_evidence[:3]),
                    priority=1,
                    risk_level=requirement.risk_level,
                    token_budget=mr_def.estimated_token_budget,
                    completion_conditions=["Emit inert DecisionProposal or safe refusal"],
                )
            )

        return tasks

    def revise_team_on_new_evidence(
        self,
        *,
        current_plan: FormationPlan,
        current_tasks: list[TaskDefinition],
        new_capabilities: list[str],
        reason: str,
        revision_number: int,
        budget: ResourceBudget,
    ) -> tuple[FormationPlan, list[TaskDefinition], TeamRevisionRecord | None]:
        """Bounded adaptive team revision (§18): adds newly needed specialists without restarting completed tasks."""
        if revision_number > self.max_revisions:
            return current_plan, current_tasks, None

        existing_ids = set(current_plan.selected_agents)
        added_agents: list[str] = []
        added_tasks: list[str] = []
        added_caps: list[str] = []
        est_tokens = current_plan.estimated_tokens

        updated_tasks = [t.model_copy(deep=True) for t in current_tasks]

        for cap in new_capabilities:
            candidates = [
                c
                for c in self.registry.by_capability(cap, enabled_only=True)
                if c.agent_id not in {"agent.critic", "agent.verification"}
            ]
            if not candidates:
                continue
            pick = candidates[0]
            if pick.agent_id in existing_ids:
                continue
            if len(existing_ids) + len(added_agents) >= budget.max_agents:
                continue
            if est_tokens + pick.estimated_token_budget > budget.max_tokens:
                continue

            existing_ids.add(pick.agent_id)
            added_agents.append(pick.agent_id)
            added_caps.append(cap)
            est_tokens += pick.estimated_token_budget

            tid = f"task-rev{revision_number}-{pick.agent_id.split('.')[-1]}"
            added_tasks.append(tid)
            new_task = TaskDefinition(
                task_id=tid,
                objective=f"Adaptive revision: {pick.name} ({reason})",
                task_type=pick.supported_task_types[0] if pick.supported_task_types else "analysis",
                assigned_agent_id=pick.agent_id,
                required_capability=cap,
                dependencies=[],
                priority=1,
                risk_level="HIGH",
                token_budget=pick.estimated_token_budget,
            )
            updated_tasks.append(new_task)
            # Wire synthesis task to depend on the newly added specialist if not yet run
            for t in updated_tasks:
                if t.task_id == "task-synthesis-mission-reasoning" and tid not in t.dependencies:
                    t.dependencies.append(tid)

        if not added_agents:
            return current_plan, current_tasks, None

        updated_plan = current_plan.model_copy(
            update={
                "selected_agents": list(current_plan.selected_agents) + added_agents,
                "estimated_tokens": est_tokens,
                "selection_rationale": f"{current_plan.selection_rationale} | Revised(+{added_agents}): {reason}",
            }
        )
        rev = TeamRevisionRecord(
            revision_number=revision_number,
            reason=reason,
            added_capabilities=added_caps,
            added_agents=added_agents,
            added_tasks=added_tasks,
        )
        return updated_plan, updated_tasks, rev

    def assign_models(
        self,
        *,
        plan: FormationPlan,
        requirement: IntelligenceRequirement,
        model_registry: ModelRegistry | None = None,
        strategy: RoutingStrategy = RoutingStrategy.RESOURCE_CONSTRAINED,
        hardware_budget: HardwareBudget | None = None,
    ) -> dict[str, RoutingDecision]:
        """Assign bounded models to selected agents via AdaptiveModelRouter (§15)."""
        router = AdaptiveModelRouter(model_registry or ModelRegistry())
        bgt = hardware_budget or HardwareBudget()
        assignments: dict[str, RoutingDecision] = {}
        for agent_id in plan.selected_agents:
            defn = self.registry.get(agent_id)
            if defn is None:
                continue
            task_type = defn.supported_task_types[0] if defn.supported_task_types else "mission_synthesis"
            assignments[agent_id] = router.route(
                RoutingRequest(
                    agent_role=defn.role,
                    task_type=task_type,
                    task_complexity=requirement.task_complexity,
                    context_size=min(2048, bgt.max_context_size),
                    strategy=strategy,
                    budget=bgt,
                )
            )
        return assignments
