"""Phase 5 Multi-Agent Orchestration API endpoints (§21)."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.context import ContextAssembler
from app.ai.contracts import ContextTrigger, DecisionProposal
from app.ai.formation import (
    ControlledAgentRegistry,
    FormationPlan,
    MultiAgentOrchestrator,
    OrchestrationRunTrace,
    ResourceBudget,
    TaskDefinition,
    TeamFormationStrategy,
)
from app.ai.routing import (
    GlobalResourceReservationManager,
    HardwareBudget,
    ModelRegistry,
    RoutingStrategy,
    clamp_hardware_budget,
)
from app.ai.service import AiService
from app.api.dependencies import get_application, get_db, get_twin_service
from app.api.routers.ai import get_ai_service
from app.application.container import Application
from app.application.twin_service import TwinService
from app.approvals.service import ApprovalService
from app.domain.enums import EventSeverity, EventSubsystem, EventType
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.platform import orm
from app.platform.db import get_session_factory
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.security import AuthenticatedOperator, OperatorRole, require_roles

router = APIRouter(prefix="/orchestration", tags=["orchestration"])


class OrchestrationStore:
    def __init__(self) -> None:
        self.runs: dict[str, OrchestrationRunTrace] = {}


@lru_cache(maxsize=1)
def get_orchestration_store() -> OrchestrationStore:
    return OrchestrationStore()


class RunOrchestrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spacecraft_id: str = "SC-1"
    mission_id: str | None = None
    objective: str = "Observe target T1 while maintaining power and thermal safety margins."
    strategy: TeamFormationStrategy | None = None
    budget: ResourceBudget = Field(default_factory=ResourceBudget)
    anomalies: list[dict[str, Any]] = Field(default_factory=list)
    incidents: list[dict[str, Any]] = Field(default_factory=list)
    enable_live_local_models: bool = False
    routing_strategy: RoutingStrategy | None = None
    hardware_budget: HardwareBudget | None = None


class RunOrchestrationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace: OrchestrationRunTrace
    proposal: DecisionProposal


@router.post("/run", response_model=RunOrchestrationResponse)
def run_orchestration(
    req: RunOrchestrationRequest,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    app: Application = Depends(get_application),
    twin_service: TwinService = Depends(get_twin_service),
    ai_service: AiService = Depends(get_ai_service),
    store: OrchestrationStore = Depends(get_orchestration_store),
    session: Session = Depends(get_db),
) -> RunOrchestrationResponse:
    """Execute Meta-Agent dynamic team formation and multi-agent orchestration (proposal-only)."""
    if req.enable_live_local_models and _actor.role != OperatorRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Only ADMIN operators may enable live local model inference on /orchestration/run.",
        )

    if not twin_service.has_twin(req.spacecraft_id):
        twin_service.engine_for(req.spacecraft_id)
    twin = twin_service.current(req.spacecraft_id)
    state = twin.state.clone()

    mission = Mission(
        mission_id=req.mission_id or new_ulid(),
        spacecraft_id=req.spacecraft_id,
        goal=MissionGoal(objective=req.objective, target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=app.settings.operational_battery_soc),
        created_at=utc_now_iso(),
    )
    runtime = app.build_runtime(mission_id=mission.mission_id, session=session, persist=True)
    executor_card = app.agents.cards()[0] if app.agents.cards() else None

    context = ContextAssembler().assemble(
        state=state,
        mission=mission,
        state_version=twin.version,
        trace_id=f"orch:{mission.mission_id}",
        trigger=ContextTrigger.ANOMALY if req.anomalies or req.incidents else ContextTrigger.OPERATOR,
        anomalies=req.anomalies,
        incidents=req.incidents,
    )

    runtime.bus.emit(
        EventType.TEAM_FORMATION_REQUESTED,
        subsystem=EventSubsystem.TEAM_FORMATION,
        component="meta_agent",
        mission_id=mission.mission_id,
        severity=EventSeverity.INFO,
        payload={"objective": req.objective},
    )

    try:
        effective_budget, requested_budget_dict, _ = clamp_hardware_budget(req.hardware_budget)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    model_registry = ModelRegistry()
    if req.enable_live_local_models:
        model_registry.probe_ollama()

    resolved_routing_strategy = req.routing_strategy or (
        RoutingStrategy.QUALITY_FIRST
        if req.enable_live_local_models
        else RoutingStrategy.RESOURCE_CONSTRAINED
    )

    global_mgr = GlobalResourceReservationManager(session_factory=get_session_factory(app.settings))

    orch = MultiAgentOrchestrator(
        tool_registry=app.registry,
        agent_registry=ControlledAgentRegistry(),
    )
    trace, proposal = orch.run(
        context=context,
        state=state,
        mission=mission,
        gate=runtime.gate,
        tool_ctx=runtime.ctx,
        executor_card=executor_card,
        budget=req.budget,
        strategy=req.strategy,
        enable_live_local_models=req.enable_live_local_models,
        model_registry=model_registry,
        routing_strategy=resolved_routing_strategy,
        hardware_budget=effective_budget if req.hardware_budget is not None else None,
        requested_hardware_budget=requested_budget_dict,
        global_resource_manager=global_mgr,
    )

    proposal = ApprovalService.persist_proposal(session, proposal)
    ai_service.proposals[proposal.proposal_id] = proposal
    store.runs[trace.run_id] = trace
    session.add(
        orm.OrchestrationRunRow(
            run_id=trace.run_id,
            trace_id=trace.trace_id,
            mission_id=trace.mission_id,
            spacecraft_id=trace.spacecraft_id,
            strategy=trace.formation_plan.strategy.value,
            team_status=trace.team_result.status,
            proposal_id=trace.proposal_id,
            timestamp=trace.timestamp,
            payload=trace.model_dump(mode="json"),
        )
    )
    for mt in trace.model_traces:
        session.add(
            orm.ModelInferenceTraceRow(
                trace_id=mt["trace_id"],
                model_id=mt["model_id"],
                provider=mt["provider"],
                agent_id=mt["agent_id"],
                mission_id=mt["mission_id"],
                task_type=mt["task_type"],
                routing_strategy=mt["routing_strategy"],
                fallback_used=bool(mt.get("fallback_used", False)),
                validation_result=mt.get("validation_result", "VALID"),
                timestamp=mt["timestamp"],
                payload=mt,
            )
        )
    session.flush()

    runtime.bus.emit(
        EventType.TEAM_FORMED,
        subsystem=EventSubsystem.TEAM_FORMATION,
        component="dynamic_team_formation_engine",
        mission_id=mission.mission_id,
        severity=EventSeverity.INFO,
        payload={
            "run_id": trace.run_id,
            "strategy": trace.formation_plan.strategy.value,
            "selected_agents": trace.formation_plan.selected_agents,
            "refused": trace.formation_plan.refused,
        },
    )
    runtime.bus.emit(
        EventType.PLAN_CREATED,
        subsystem=EventSubsystem.PLANNER,
        component="multi_agent_orchestrator",
        mission_id=mission.mission_id,
        severity=EventSeverity.INFO,
        payload={
            "run_id": trace.run_id,
            "proposal_id": proposal.proposal_id,
            "team_status": trace.team_result.status,
        },
    )
    return RunOrchestrationResponse(trace=trace, proposal=proposal)


@router.get("/runs", response_model=list[OrchestrationRunTrace])
def list_runs(
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    store: OrchestrationStore = Depends(get_orchestration_store),
    session: Session = Depends(get_db),
) -> list[OrchestrationRunTrace]:
    rows = list(
        session.execute(
            select(orm.OrchestrationRunRow)
            .order_by(orm.OrchestrationRunRow.timestamp.desc())
            .limit(100)
        ).scalars()
    )
    if rows:
        return [OrchestrationRunTrace.model_validate(r.payload) for r in rows]
    return list(reversed(list(store.runs.values())))


def _load_run_or_404(
    run_id: str,
    store: OrchestrationStore,
    session: Session,
) -> OrchestrationRunTrace:
    row = session.get(orm.OrchestrationRunRow, run_id)
    if row is not None:
        return OrchestrationRunTrace.model_validate(row.payload)
    run = store.runs.get(run_id)
    if run is not None:
        return run
    raise HTTPException(status_code=404, detail=f"orchestration run '{run_id}' not found")


@router.get("/runs/{run_id}", response_model=OrchestrationRunTrace)
def get_run(
    run_id: str,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    store: OrchestrationStore = Depends(get_orchestration_store),
    session: Session = Depends(get_db),
) -> OrchestrationRunTrace:
    return _load_run_or_404(run_id, store, session)


@router.get("/runs/{run_id}/team", response_model=FormationPlan)
def get_run_team(
    run_id: str,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    store: OrchestrationStore = Depends(get_orchestration_store),
    session: Session = Depends(get_db),
) -> FormationPlan:
    return _load_run_or_404(run_id, store, session).formation_plan


@router.get("/runs/{run_id}/tasks", response_model=list[TaskDefinition])
def get_run_tasks(
    run_id: str,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    store: OrchestrationStore = Depends(get_orchestration_store),
    session: Session = Depends(get_db),
) -> list[TaskDefinition]:
    return _load_run_or_404(run_id, store, session).tasks
