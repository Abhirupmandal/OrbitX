"""Phase 5 Reproducible Benchmark & Baseline Evaluation Framework (§24)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from pydantic import BaseModel, ConfigDict

from app.ai.context import ContextAssembler
from app.ai.contracts import ContextTrigger
from app.ai.formation.contracts import ResourceBudget, TeamFormationStrategy
from app.ai.formation.orchestrator import MultiAgentOrchestrator
from app.ai.formation.registry import ControlledAgentRegistry
from app.ai.runtime import AgentRuntime
from app.ai.tools import AiToolBroker
from app.ai.validation import DecisionProposalValidator
from app.application.container import Application
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid


class BaselineMetricRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline: str
    scenario: str
    agent_count: int
    tasks_completed: int
    model_calls: int
    tool_calls: int
    tokens_used: int
    latency_ms: float
    compute_cost: float
    evidence_count: int
    proposal_valid: bool
    safety_violations: int
    refused: bool


@dataclass
class Phase5Evaluator:
    """Compares Baselines A–E across identical scenarios and initial states."""

    app: Application

    def evaluate_scenario(
        self,
        *,
        scenario_name: str,
        state: SpacecraftState,
        anomalies: Sequence[dict] = (),
        incidents: Sequence[dict] = (),
    ) -> list[BaselineMetricRecord]:
        mission = Mission(
            mission_id=new_ulid(),
            spacecraft_id=state.spacecraft_id,
            goal=MissionGoal(objective=f"Evaluate {scenario_name}", target_id="T1"),
            constraints=MissionConstraints(min_battery_soc=0.30),
            created_at=utc_now_iso(),
        )
        context = ContextAssembler().assemble(
            state=state,
            mission=mission,
            trigger=ContextTrigger.ANOMALY if anomalies or incidents else ContextTrigger.OPERATOR,
            anomalies=anomalies,
            incidents=incidents,
        )
        runtime = self.app.build_runtime(mission_id=mission.mission_id, persist=False)
        executor_card = self.app.agents.cards()[0] if self.app.agents.cards() else None
        results: list[BaselineMetricRecord] = []

        # Baseline A: Single MissionReasoningAgent
        broker = AiToolBroker(self.app.registry)
        single_res = AgentRuntime(broker=broker).run(
            context=context, state=state, tool_ctx=runtime.ctx
        )
        val_a = DecisionProposalValidator(self.app.registry).evaluate(
            single_res.proposal,
            state=state,
            mission=mission,
            gate=runtime.gate,
            agent_card=executor_card,
        )
        results.append(
            BaselineMetricRecord(
                baseline="A_SINGLE_AGENT",
                scenario=scenario_name,
                agent_count=1,
                tasks_completed=1,
                model_calls=single_res.trace.iterations,
                tool_calls=len(single_res.trace.tool_calls),
                tokens_used=single_res.trace.tokens_in + single_res.trace.tokens_out,
                latency_ms=single_res.trace.latency_ms,
                compute_cost=1.5,
                evidence_count=len(val_a.proposal.evidence),
                proposal_valid=val_a.proposal.validation_status.value == "VALID",
                safety_violations=0 if val_a.all_passed else 1,
                refused=bool(val_a.proposal.refusal_reason),
            )
        )

        # Baselines B–E via MultiAgentOrchestrator
        orch = MultiAgentOrchestrator(
            tool_registry=self.app.registry,
            agent_registry=ControlledAgentRegistry(),
        )
        configs = [
            ("B_STATIC_TEAM", TeamFormationStrategy.RESOURCE_CONSTRAINED, ResourceBudget(max_agents=4)),
            ("C_STATIC_FALLBACK", TeamFormationStrategy.FALLBACK, ResourceBudget()),
            ("D_DYNAMIC_FORMATION", None, ResourceBudget()),
            ("E_DYNAMIC_RISK_AWARE", TeamFormationStrategy.RISK_AWARE, ResourceBudget()),
        ]
        for label, strat, bgt in configs:
            trace, prop = orch.run(
                context=context,
                state=state,
                mission=mission,
                gate=runtime.gate,
                tool_ctx=runtime.ctx,
                executor_card=executor_card,
                budget=bgt,
                strategy=strat,
            )
            ru = trace.team_result.resource_usage
            results.append(
                BaselineMetricRecord(
                    baseline=label,
                    scenario=scenario_name,
                    agent_count=len(trace.formation_plan.selected_agents),
                    tasks_completed=ru.tasks_executed,
                    model_calls=ru.model_calls,
                    tool_calls=ru.tool_calls,
                    tokens_used=ru.tokens_used,
                    latency_ms=ru.runtime_ms,
                    compute_cost=round(ru.compute_cost, 3),
                    evidence_count=len(trace.team_result.evidence_refs),
                    proposal_valid=prop.validation_status.value == "VALID",
                    safety_violations=0 if prop.safety_status.value != "REJECTED" else 1,
                    refused=trace.formation_plan.refused or bool(prop.refusal_reason),
                )
            )

        return results
