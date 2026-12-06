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
from app.ai.model import OllamaModelAdapter
from app.ai.routing import (
    GlobalReservationResult,
    GlobalResourceReservationManager,
    HardwareBudget,
    HardwareBudgetEnforcer,
    ModelInferenceTrace,
    ModelRegistry,
    RoutingDecision,
    RoutingStrategy,
)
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
        enable_model_routing: bool = True,
        enable_live_local_models: bool = False,
        model_registry: ModelRegistry | None = None,
        routing_strategy: RoutingStrategy = RoutingStrategy.RESOURCE_CONSTRAINED,
        hardware_budget: HardwareBudget | None = None,
        requested_hardware_budget: dict | None = None,
        global_resource_manager: GlobalResourceReservationManager | None = None,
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

        # 1b. Adaptive model assignment (Phase 6.1) — only for selected agents
        hw_budget = hardware_budget or HardwareBudget()
        enforcer = HardwareBudgetEnforcer(hw_budget)
        active_model_registry = model_registry or ModelRegistry()
        model_assignments: dict[str, RoutingDecision] = {}
        assignment_fallback_reason: str | None = None
        if enable_model_routing:
            try:
                model_assignments = self._meta.assign_models(
                    plan=plan,
                    requirement=requirement,
                    model_registry=active_model_registry,
                    strategy=routing_strategy,
                    hardware_budget=hw_budget,
                )
            except Exception as exc:  # noqa: BLE001 - assignment failure falls back safely
                assignment_fallback_reason = f"model_assignment_error: {exc}"
                model_assignments = {
                    aid: RoutingDecision(
                        selected_model_id="orbitx-deterministic-baseline",
                        selected_provider="deterministic_fallback",
                        fallback_model_id="orbitx-deterministic-baseline",
                        strategy=RoutingStrategy.DETERMINISTIC_FALLBACK,
                        rationale=assignment_fallback_reason,
                        used_cpu_fallback=True,
                        used_deterministic_fallback=True,
                    )
                    for aid in plan.selected_agents
                }

        model_traces: list[ModelInferenceTrace] = []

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

            # Bounded parallel execution with HardwareBudgetEnforcer + GlobalResourceReservationManager
            reservations = {}
            global_reservations: dict[str, GlobalReservationResult] = {}
            if enable_model_routing:
                for t in batch:
                    per_run_resv = enforcer.try_reserve(estimated_tokens=t.token_budget)
                    reservations[t.task_id] = per_run_resv
                    if global_resource_manager is not None and per_run_resv.granted:
                        dec_t = model_assignments.get(t.assigned_agent_id)
                        if (
                            dec_t is not None
                            and dec_t.selected_provider not in {None, "deterministic_fallback"}
                            and dec_t.selected_model_id
                        ):
                            mdef_t = active_model_registry.get(dec_t.selected_model_id)
                            eff_t = (
                                hw_budget.max_inference_time_s
                                if (
                                    enable_live_local_models
                                    and t.assigned_agent_id == "agent.mission_reasoning"
                                )
                                else min(t.timeout_s, hw_budget.max_inference_time_s)
                            )
                            global_reservations[t.task_id] = global_resource_manager.try_reserve(
                                owner_id=run_id,
                                model_id=dec_t.selected_model_id,
                                provider=dec_t.selected_provider,
                                vram_mb=mdef_t.estimated_vram_mb if mdef_t else 0,
                                ram_mb=mdef_t.estimated_ram_mb if mdef_t else 0,
                                lifetime_s=eff_t + 5.0,
                            )

            pool = ThreadPoolExecutor(max_workers=min(len(batch), res_budget.max_parallel_tasks))
            try:
                futures = {}
                for t in batch:
                    agent_def = self._agent_registry.get(t.assigned_agent_id)
                    assert agent_def is not None
                    records_by_id[t.task_id].status = TaskStatus.RUNNING
                    records_by_id[t.task_id].attempts += 1
                    task_adapter = None
                    task_provider = "deterministic_fallback"
                    resv = reservations.get(t.task_id)
                    g_resv = global_reservations.get(t.task_id)
                    global_granted = g_resv is None or g_resv.granted
                    effective_timeout = (
                        hw_budget.max_inference_time_s
                        if (
                            enable_live_local_models
                            and enable_model_routing
                            and t.assigned_agent_id == "agent.mission_reasoning"
                        )
                        else (
                            min(t.timeout_s, hw_budget.max_inference_time_s)
                            if enable_model_routing
                            else t.timeout_s
                        )
                    )
                    if (
                        enable_live_local_models
                        and enable_model_routing
                        and t.assigned_agent_id == "agent.mission_reasoning"
                        and resv is not None
                        and resv.granted
                        and global_granted
                    ):
                        dec = model_assignments.get(t.assigned_agent_id)
                        if dec and dec.selected_provider == "ollama" and dec.selected_model_id:
                            mdef = active_model_registry.get(dec.selected_model_id)
                            tag = (
                                mdef.configuration.get("ollama_tag", dec.selected_model_id)
                                if mdef
                                else dec.selected_model_id
                            )
                            task_adapter = OllamaModelAdapter(model=str(tag))
                            task_provider = "ollama"
                    futures[t.task_id] = pool.submit(
                        self._specialists.run_task,
                        agent_def=agent_def,
                        task=t,
                        context=context,
                        state=state,
                        tool_ctx=tool_ctx,
                        prior_outputs=dict(outputs_by_task),
                        model_adapter=task_adapter,
                        model_provider=task_provider,
                        model_timeout_s=effective_timeout,
                        max_context_size=hw_budget.max_context_size,
                        use_minimal_semantic=(
                            enable_live_local_models and t.assigned_agent_id == "agent.mission_reasoning"
                        ),
                        budget_enforcer=enforcer,
                    )

                batch_t0 = time.perf_counter()
                for t in batch:
                    pending_ids.discard(t.task_id)
                    execution_order.append(t.task_id)
                    agent_def = self._agent_registry.get(t.assigned_agent_id)
                    assert agent_def is not None
                    resv = reservations.get(t.task_id)
                    effective_timeout = (
                        hw_budget.max_inference_time_s
                        if (
                            enable_live_local_models
                            and enable_model_routing
                            and t.assigned_agent_id == "agent.mission_reasoning"
                        )
                        else (
                            min(t.timeout_s, hw_budget.max_inference_time_s)
                            if enable_model_routing
                            else t.timeout_s
                        )
                    )
                    elapsed_batch = time.perf_counter() - batch_t0
                    remaining_timeout = max(0.001, effective_timeout - elapsed_batch)
                    task_t0 = time.perf_counter()
                    out = None
                    trace_status = "SUCCESS"
                    termination_outcome = "COMPLETED"
                    failure_reason: str | None = None
                    try:
                        out = futures[t.task_id].result(timeout=remaining_timeout)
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
                            trace_status = "FAILED"
                            termination_outcome = "FAILED"
                            failure_reason = out.error or "specialist_failed"
                            records_by_id[t.task_id].status = TaskStatus.FAILED
                            records_by_id[t.task_id].error = failure_reason
                    except FuturesTimeoutError:
                        futures[t.task_id].cancel()
                        trace_status = "TIMEOUT"
                        termination_outcome = "THREAD_ABANDONED_ON_TIMEOUT"
                        failure_reason = f"timeout after {effective_timeout}s"
                        records_by_id[t.task_id].status = TaskStatus.TIMED_OUT
                        records_by_id[t.task_id].error = failure_reason
                    except Exception as exc:  # noqa: BLE001
                        trace_status = "FAILED"
                        termination_outcome = "FAILED"
                        failure_reason = str(exc)
                        records_by_id[t.task_id].status = TaskStatus.FAILED
                        records_by_id[t.task_id].error = failure_reason
                    finally:
                        if enable_model_routing and resv is not None:
                            mi = None
                            if out is not None:
                                for fact in out.facts:
                                    if isinstance(fact, dict) and "model_inference" in fact:
                                        mi = fact["model_inference"]
                                        break
                            if mi is not None:
                                tok_in = int(mi.get("tokens_in", 0))
                                tok_out = int(mi.get("output_tokens", mi.get("tokens_out", 0)))
                                actual_tok = tok_in + tok_out
                                tok_src = str(mi.get("token_source", "MEASURED"))
                                mem_mb = mi.get("measured_memory_mb")
                                mem_src = str(mi.get("memory_source", "UNAVAILABLE"))
                                val_res = str(mi.get("validation_result", "VALID"))
                                term_out = str(mi.get("termination_outcome", termination_outcome))
                                exec_bnd = str(mi.get("execution_boundary", "IN_PROCESS_THREAD"))
                            else:
                                actual_tok = out.tokens_used if out is not None else 0
                                tok_in = actual_tok
                                tok_out = 0
                                tok_src = "ESTIMATED"
                                mem_mb = None
                                mem_src = None
                                val_res = "VALID" if trace_status == "SUCCESS" else "INVALID"
                                term_out = termination_outcome
                                exec_bnd = "IN_PROCESS_THREAD"

                            budget_after = enforcer.release(resv, actual_tokens=actual_tok)
                            g_resv = global_reservations.get(t.task_id)
                            g_rel_outcome: str | None = None
                            if g_resv is not None and g_resv.granted and global_resource_manager is not None:
                                g_rel_outcome = global_resource_manager.release(
                                    g_resv.reservation_id,
                                    outcome="RELEASED" if trace_status == "SUCCESS" else trace_status,
                                )
                            g_denied = g_resv is not None and not g_resv.granted
                            dec = model_assignments.get(t.assigned_agent_id)
                            fb_used = (
                                (not resv.granted)
                                or g_denied
                                or (trace_status == "TIMEOUT")
                                or bool(mi.get("fallback_used")) if mi is not None else False
                            ) or (
                                (not resv.granted)
                                or g_denied
                                or (trace_status == "TIMEOUT")
                                or (dec.used_deterministic_fallback if dec else True)
                                or bool(assignment_fallback_reason)
                            )
                            use_det_fb = (
                                (not resv.granted) or g_denied or (trace_status == "TIMEOUT") or (dec is None)
                            )
                            model_id = (
                                "orbitx-deterministic-baseline"
                                if use_det_fb
                                else (dec.selected_model_id or dec.fallback_model_id)
                            )
                            provider = (
                                "deterministic_fallback"
                                if use_det_fb
                                else (dec.selected_provider or "deterministic_fallback")
                            )
                            mdef = active_model_registry.get(model_id)
                            if mem_src is None:
                                mem_src = "ESTIMATED" if mdef else "UNAVAILABLE"
                            if not resv.granted and trace_status == "SUCCESS":
                                term_out = "BUDGET_DENIED"
                            elif g_denied and trace_status == "SUCCESS":
                                term_out = "GLOBAL_CAPACITY_DENIED"
                            model_traces.append(
                                ModelInferenceTrace(
                                    trace_id=new_ulid(),
                                    orchestration_run_id=run_id,
                                    model_id=model_id,
                                    provider=provider,
                                    model_version=mdef.version if mdef else "6.0.0",
                                    agent_id=t.assigned_agent_id,
                                    mission_id=mission.mission_id,
                                    task_type=t.task_type,
                                    routing_strategy=dec.strategy if dec else routing_strategy,
                                    context_size=min(2048, hw_budget.max_context_size),
                                    input_tokens=tok_in,
                                    output_tokens=tok_out,
                                    token_source=tok_src,
                                    latency_ms=round((time.perf_counter() - task_t0) * 1000.0, 3),
                                    measured_memory_mb=mem_mb,
                                    memory_source=mem_src,
                                    estimated_compute_cost=(
                                        dec.estimated_compute_cost if dec else 0.5
                                    ),
                                    fallback_used=fb_used,
                                    fallback_reason=(
                                        resv.exhaustion_reason
                                        or (g_resv.denial_reason if g_resv and not g_resv.granted else None)
                                        or (mi.get("fallback_reason") if mi else None)
                                        or (failure_reason if trace_status == "TIMEOUT" else None)
                                        or assignment_fallback_reason
                                        or (dec.rationale if fb_used and dec else None)
                                    ),
                                    budget_exhaustion_reason=resv.exhaustion_reason,
                                    requested_budget=requested_hardware_budget,
                                    effective_budget=hw_budget.model_dump(mode="json"),
                                    budget_before=resv.budget_before,
                                    budget_after=budget_after,
                                    global_reservation_id=g_resv.reservation_id if g_resv else None,
                                    global_capacity=g_resv.capacity if g_resv else None,
                                    global_reserved_before=g_resv.reserved_before if g_resv else None,
                                    global_reserved_after=g_resv.reserved_after if g_resv else None,
                                    global_reservation_outcome=(
                                        g_resv.outcome if g_resv else "NOT_REQUIRED"
                                    ),
                                    global_denial_reason=(
                                        g_resv.denial_reason if g_resv and not g_resv.granted else None
                                    ),
                                    global_release_outcome=g_rel_outcome,
                                    status=(
                                        "FALLBACK"
                                        if (
                                            (not resv.granted or g_denied or (mi and mi.get("fallback_used")))
                                            and trace_status == "SUCCESS"
                                        )
                                        else trace_status
                                    ),
                                    termination_outcome=term_out,
                                    execution_boundary=exec_bnd,
                                    validation_result=val_res,
                                    failure_reason=failure_reason,
                                    quantization=mdef.quantization if mdef else "NONE",
                                    timestamp=utc_now_iso(),
                                )
                            )
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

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
            model_assignments={k: v.model_dump(mode="json") for k, v in model_assignments.items()},
            model_traces=[mt.model_dump(mode="json") for mt in model_traces],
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
