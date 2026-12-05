"""Multi-Agent Orchestrator (Phase 5 §13–18, §20)."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError

from app.ai.contracts import (
    AiContext,
    Assumption,
    ClaimCategory,
    DecisionProposal,
    EvidenceRef,
    ExpectedOutcome,
    ProposalSafetyStatus,
    ProposalValidationStatus,
    ProposedActionRef,
    RiskItem,
)
from app.ai.formation.contracts import (
    AgentHandoff,
    FormationPlan,
    OrchestrationRunTrace,
    ResourceBudget,
    ResourceUsage,
    SpecialistOutput,
    TaskDefinition,
    TaskExecutionRecord,
    TaskStatus,
    TeamFormationStrategy,
    TeamResult,
    TeamRevisionRecord,
)
from app.ai.formation.critic import CriticAgent, VerificationAgent
from app.ai.formation.meta_agent import MetaAgent
from app.ai.formation.registry import ControlledAgentRegistry
from app.ai.formation.specialists import SpecialistRunner
from app.ai.formation.task_graph import TaskDependencyGraph, TaskGraphValidationError
from app.ai.tools import AiToolBroker
from app.ai.validation import DecisionProposalValidator
from app.domain.agent import AgentCard
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.safety.gate import ExecutionGate
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry


class MultiAgentOrchestrator:
    """Executes a validated FormationPlan + TaskDependencyGraph with bounded resources."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        agent_registry: ControlledAgentRegistry | None = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._agent_registry = agent_registry or ControlledAgentRegistry()
        self._broker = AiToolBroker(tool_registry)
        self._meta = MetaAgent(self._agent_registry)
        self._specialists = SpecialistRunner(self._broker)
        self._critic = CriticAgent(max_rounds=2)
        self._verifier = VerificationAgent()
        self._validator = DecisionProposalValidator(tool_registry)

    def run(
        self,
        *,
        context: AiContext,
        state: SpacecraftState,
        mission: Mission,
        gate: ExecutionGate,
        tool_ctx: ToolContext,
        executor_card: AgentCard | None = None,
        budget: ResourceBudget | None = None,
        strategy: TeamFormationStrategy | None = None,
        enable_adaptive_revision: bool = True,
        enable_critic: bool = True,
        enable_verification: bool = True,
    ) -> tuple[OrchestrationRunTrace, DecisionProposal]:
        t0 = time.perf_counter()
        res_budget = budget or ResourceBudget()
        run_id = new_ulid()

        # 1. Intelligence Requirement Analysis & Dynamic Team Formation
        requirement = self._meta.analyze_requirements(context, budget=res_budget)
        plan = self._meta.form_team(
            requirement=requirement,
            context=context,
            budget=res_budget,
            strategy=strategy,
        )

        if plan.refused:
            return self._refused_outcome(
                run_id=run_id,
                context=context,
                mission=mission,
                requirement=requirement,
                plan=plan,
                state=state,
                gate=gate,
                executor_card=executor_card,
                reason=plan.refusal_reason or "TEAM_FORMATION_REFUSED",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        tasks = self._meta.decompose_tasks(plan=plan, requirement=requirement)
        try:
            graph = TaskDependencyGraph(tasks, registry=self._agent_registry, budget=res_budget)
        except TaskGraphValidationError as exc:
            refused_plan = plan.model_copy(
                update={"refused": True, "refusal_reason": f"INVALID_TASK_GRAPH: {exc}"}
            )
            return self._refused_outcome(
                run_id=run_id,
                context=context,
                mission=mission,
                requirement=requirement,
                plan=refused_plan,
                state=state,
                gate=gate,
                executor_card=executor_card,
                reason=str(exc),
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # 2. Execute DAG batches with bounded parallelism & resource enforcement
        records_by_id: dict[str, TaskExecutionRecord] = {
            t.task_id: TaskExecutionRecord(
                task_id=t.task_id,
                assigned_agent_id=t.assigned_agent_id,
                status=TaskStatus.PENDING,
                dependencies=list(t.dependencies),
            )
            for t in tasks
        }
        outputs_by_task: dict[str, SpecialistOutput] = {}
        handoffs: list[AgentHandoff] = []
        revisions: list[TeamRevisionRecord] = []
        execution_order: list[str] = []
        parallel_groups: list[list[str]] = []

        usage = ResourceUsage(agents_used=len(plan.selected_agents))
        revision_count = 0

        pending_ids = set(records_by_id.keys())
        while pending_ids:
            # Find ready tasks whose dependencies are all completed
            ready: list[TaskDefinition] = []
            for tid in sorted(pending_ids):
                t = graph.task(tid)
                dep_statuses = [records_by_id[d].status for d in t.dependencies]
                if any(
                    s in {TaskStatus.FAILED, TaskStatus.TIMED_OUT, TaskStatus.SKIPPED_DEPENDENCY_FAILED}
                    for s in dep_statuses
                ):
                    records_by_id[tid].status = TaskStatus.SKIPPED_DEPENDENCY_FAILED
                    records_by_id[tid].error = "upstream dependency failed"
                    pending_ids.remove(tid)
                    continue
                if all(s == TaskStatus.COMPLETED for s in dep_statuses):
                    ready.append(t)

            if not ready:
                break

            # Enforce ResourceBudget before dispatching batch
            elapsed_s = time.perf_counter() - t0
            if elapsed_s >= res_budget.max_runtime_s:
                usage.exhausted = True
                usage.exhaustion_reason = "max_runtime_s exceeded"
                break
            if usage.tokens_used >= res_budget.max_tokens:
                usage.exhausted = True
                usage.exhaustion_reason = "max_tokens exceeded"
                break
            if usage.model_calls >= res_budget.max_model_calls:
                usage.exhausted = True
                usage.exhaustion_reason = "max_model_calls exceeded"
                break
            if usage.tool_calls >= res_budget.max_tool_calls:
                usage.exhausted = True
                usage.exhaustion_reason = "max_tool_calls exceeded"
                break
            if usage.compute_cost >= res_budget.max_compute_cost:
                usage.exhausted = True
                usage.exhaustion_reason = "max_compute_cost exceeded"
                break

            batch = ready[: res_budget.max_parallel_tasks]
            parallel_groups.append([t.task_id for t in batch])

            # Record validated AgentHandoffs for tasks with dependencies
            for t in batch:
                for dep_id in t.dependencies:
                    dep_out = outputs_by_task.get(dep_id)
                    if dep_out is not None:
                        handoffs.append(
                            AgentHandoff(
                                handoff_id=new_ulid(),
                                source_agent=dep_out.agent_id,
                                destination_agent=t.assigned_agent_id,
                                task_id=t.task_id,
                                handoff_reason="dependency_evidence_transfer",
                                evidence_refs=list(dep_out.evidence_refs),
                                required_inputs={"summary": dep_out.summary},
                                budget_allocation=t.token_budget,
                                trace_id=context.trace_id,
                            )
                        )

            # Bounded parallel execution
            with ThreadPoolExecutor(max_workers=min(len(batch), res_budget.max_parallel_tasks)) as pool:
                futures = {}
                for t in batch:
                    agent_def = self._agent_registry.get(t.assigned_agent_id)
                    assert agent_def is not None
                    records_by_id[t.task_id].status = TaskStatus.RUNNING
                    records_by_id[t.task_id].attempts += 1
                    futures[t.task_id] = pool.submit(
                        self._specialists.run_task,
                        agent_def=agent_def,
                        task=t,
                        context=context,
                        state=state,
                        tool_ctx=tool_ctx,
                        prior_outputs=dict(outputs_by_task),
                    )

                for t in batch:
                    pending_ids.discard(t.task_id)
                    execution_order.append(t.task_id)
                    agent_def = self._agent_registry.get(t.assigned_agent_id)
                    assert agent_def is not None
                    try:
                        out = futures[t.task_id].result(timeout=t.timeout_s)
                        usage.tasks_executed += 1
                        usage.model_calls += 1
                        usage.tool_calls += len(out.tools_called)
                        usage.tokens_used += out.tokens_used
                        usage.compute_cost += agent_def.estimated_compute_cost
                        if out.succeeded:
                            records_by_id[t.task_id].status = TaskStatus.COMPLETED
                            records_by_id[t.task_id].output = out
                            outputs_by_task[t.task_id] = out
                        else:
                            records_by_id[t.task_id].status = TaskStatus.FAILED
                            records_by_id[t.task_id].error = out.error or "specialist_failed"
                    except FuturesTimeoutError:
                        records_by_id[t.task_id].status = TaskStatus.TIMED_OUT
                        records_by_id[t.task_id].error = f"timeout after {t.timeout_s}s"
                    except Exception as exc:  # noqa: BLE001
                        records_by_id[t.task_id].status = TaskStatus.FAILED
                        records_by_id[t.task_id].error = str(exc)

            # Optional bounded adaptive revision if specialist discovered thermal/comms issue not yet covered
            if enable_adaptive_revision and revision_count < self._meta.max_revisions:
                therm_status = str(context.spacecraft.thermal_state.get("status", "NOMINAL"))
                if therm_status != "NOMINAL" and "agent.thermal_analysis" not in plan.selected_agents:
                    revision_count += 1
                    plan, tasks, rev = self._meta.revise_team_on_new_evidence(
                        current_plan=plan,
                        current_tasks=tasks,
                        new_capabilities=["thermal_analysis", "safety_review"],
                        reason=f"thermal status={therm_status}",
                        revision_number=revision_count,
                        budget=res_budget,
                    )
                    if rev is not None:
                        revisions.append(rev)
                        for nt in tasks:
                            if nt.task_id not in records_by_id:
                                records_by_id[nt.task_id] = TaskExecutionRecord(
                                    task_id=nt.task_id,
                                    assigned_agent_id=nt.assigned_agent_id,
                                    status=TaskStatus.PENDING,
                                    dependencies=list(nt.dependencies),
                                )
                                pending_ids.add(nt.task_id)
                        graph = TaskDependencyGraph(tasks, registry=self._agent_registry, budget=res_budget)

        # Mark any remaining pending tasks as cancelled if budget exhausted
        for tid in list(pending_ids):
            records_by_id[tid].status = TaskStatus.CANCELLED
            records_by_id[tid].error = usage.exhaustion_reason or "budget_exhausted"

        usage.runtime_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        # 3. Aggregate TeamResult
        successful = [r.output for r in records_by_id.values() if r.status == TaskStatus.COMPLETED and r.output]
        failed = [r for r in records_by_id.values() if r.status != TaskStatus.COMPLETED]
        all_refs: list[str] = []
        all_assumptions: list[str] = []
        all_recs: list[dict] = []
        for out in successful:
            for ref in out.evidence_refs:
                if ref not in all_refs:
                    all_refs.append(ref)
            all_assumptions.extend(out.assumptions)
            all_recs.extend(out.recommendations)

        if usage.exhausted or failed:
            team_status = "INCOMPLETE"
        elif successful:
            team_status = "COMPLETED"
        else:
            team_status = "FAILED"

        avg_conf = (
            round(sum(o.confidence for o in successful) / len(successful), 3)
            if successful
            else 0.0
        )

        team_result = TeamResult(
            mission_id=mission.mission_id,
            status=team_status,
            successful_outputs=successful,
            failed_outputs=failed,
            unresolved_questions=[r.error or r.task_id for r in failed],
            evidence_refs=all_refs,
            assumptions=all_assumptions,
            recommendations=all_recs,
            overall_confidence=avg_conf,
            resource_usage=usage,
        )

        # 4. Critic & Verification (bounded advisory review)
        if enable_critic:
            critic_report, conflicts = self._critic.review(team_result=team_result, context=context)
            team_result = team_result.model_copy(
                update={"critic_report": critic_report, "conflicts": conflicts}
            )

        # 5. Build inert DecisionProposal and validate through Phase 4 ExecutionGate
        proposal = self._build_proposal(
            context=context,
            mission=mission,
            team_result=team_result,
            all_refs=all_refs,
        )
        if enable_verification:
            verif = self._verifier.verify(
                team_result=team_result,
                proposal=proposal,
                context=context,
                registry=self._agent_registry,
            )
            team_result = team_result.model_copy(update={"verification_report": verif})

        val_outcome = self._validator.evaluate(
            proposal,
            state=state,
            mission=mission,
            gate=gate,
            agent_card=executor_card,
        )
        final_proposal = val_outcome.proposal

        trace = OrchestrationRunTrace(
            run_id=run_id,
            trace_id=context.trace_id,
            mission_id=mission.mission_id,
            spacecraft_id=state.spacecraft_id,
            context_id=context.context_id,
            requirements=requirement,
            formation_plan=plan,
            tasks=tasks,
            task_records=list(records_by_id.values()),
            parallel_groups=parallel_groups,
            execution_order=execution_order,
            handoffs=handoffs,
            revisions=revisions,
            team_result=team_result,
            proposal_id=final_proposal.proposal_id,
            timestamp=utc_now_iso(),
        )
        return trace, final_proposal

    def _build_proposal(
        self,
        *,
        context: AiContext,
        mission: Mission,
        team_result: TeamResult,
        all_refs: list[str],
    ) -> DecisionProposal:
        proposed_actions: list[ProposedActionRef] = []
        if team_result.status == "COMPLETED" and not team_result.conflicts:
            for rec in team_result.recommendations:
                if "tool_name" in rec and "proposal_ref_id" in rec:
                    proposed_actions.append(ProposedActionRef.model_validate(rec))

        evidence = [
            EvidenceRef(
                category=ClaimCategory.FACT,
                provenance_ref_id=ref_id,
                claim="Verified specialist/context provenance reference.",
            )
            for ref_id in all_refs[:5]
        ]
        summary = " | ".join(o.summary for o in team_result.successful_outputs) or (
            "No specialist outputs completed."
        )
        refusal = None
        if team_result.status != "COMPLETED":
            refusal = f"TEAM_RESULT_{team_result.status}"
        elif team_result.conflicts:
            refusal = "CONFLICTING_SPECIALIST_CONCLUSIONS"

        return DecisionProposal(
            proposal_id=new_ulid(),
            mission_id=mission.mission_id,
            agent_id="agent.mission_reasoning",
            objective=mission.goal.objective,
            situation_summary=summary[:1000],
            situation_category=ClaimCategory.INFERENCE,
            assumptions=[Assumption(statement=a) for a in team_result.assumptions[:5]],
            proposed_actions=proposed_actions,
            expected_outcomes=[
                ExpectedOutcome(
                    summary="Multi-agent synthesis evaluated via ExecutionGate.",
                    premise_refs=all_refs[:3],
                )
            ],
            risks=[
                RiskItem(
                    description=c.descriptions[0],
                    severity="HIGH",
                )
                for c in team_result.conflicts
            ],
            evidence=evidence,
            confidence=team_result.overall_confidence,
            requires_human_approval=True,
            validation_status=(
                ProposalValidationStatus.INSUFFICIENT_EVIDENCE
                if refusal
                else ProposalValidationStatus.UNTESTED
            ),
            safety_status=ProposalSafetyStatus.UNCHECKED,
            refusal_reason=refusal,
            timestamp=utc_now_iso(),
        )

    def _refused_outcome(
        self,
        *,
        run_id: str,
        context: AiContext,
        mission: Mission,
        requirement,
        plan: FormationPlan,
        state: SpacecraftState,
        gate: ExecutionGate,
        executor_card: AgentCard | None,
        reason: str,
        elapsed_ms: float,
    ) -> tuple[OrchestrationRunTrace, DecisionProposal]:
        team_result = TeamResult(
            mission_id=mission.mission_id,
            status="REFUSED",
            unresolved_questions=[reason],
            overall_confidence=0.0,
            resource_usage=ResourceUsage(runtime_ms=round(elapsed_ms, 3)),
        )
        proposal = DecisionProposal(
            proposal_id=new_ulid(),
            mission_id=mission.mission_id,
            agent_id="agent.mission_reasoning",
            objective=mission.goal.objective,
            situation_summary=f"Team formation refused: {reason}",
            situation_category=ClaimCategory.INFERENCE,
            proposed_actions=[],
            evidence=[],
            confidence=0.0,
            requires_human_approval=True,
            validation_status=ProposalValidationStatus.INSUFFICIENT_EVIDENCE,
            safety_status=ProposalSafetyStatus.UNCHECKED,
            refusal_reason=reason,
            timestamp=utc_now_iso(),
        )
        val_outcome = self._validator.evaluate(
            proposal, state=state, mission=mission, gate=gate, agent_card=executor_card
        )
        trace = OrchestrationRunTrace(
            run_id=run_id,
            trace_id=context.trace_id,
            mission_id=mission.mission_id,
            spacecraft_id=state.spacecraft_id,
            context_id=context.context_id,
            requirements=requirement,
            formation_plan=plan,
            team_result=team_result,
            proposal_id=val_outcome.proposal.proposal_id,
            timestamp=utc_now_iso(),
        )
        return trace, val_outcome.proposal
