"""Phase 4 AI API endpoints (read-only context + proposal-only reasoning + Gate evaluation)."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.ai.agents import MissionReasoningAgent
from app.ai.contracts import AiContext, AiRunTrace, ContextTrigger, DecisionProposal
from app.ai.service import AiService
from app.api.dependencies import get_application, get_db, get_twin_service
from app.application.container import Application
from app.application.twin_service import TwinService
from app.approvals.service import ApprovalService
from app.domain.enums import EventSeverity, EventSubsystem, EventType
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid

router = APIRouter(prefix="/ai", tags=["ai"])


@lru_cache(maxsize=1)
def get_ai_service() -> AiService:
    """Process-wide Phase 4 AI service singleton (API layer only)."""
    return AiService(registry=get_application().registry)


class AiProposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spacecraft_id: str = "SC-1"
    mission_id: str | None = None
    objective: str = "Observe target T1 while maintaining power and thermal safety margins."
    min_battery_soc: float = Field(default=0.30, ge=0.0, le=1.0)
    trigger: ContextTrigger = ContextTrigger.OPERATOR


class AiProposeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: AiContext
    proposal: DecisionProposal
    trace: AiRunTrace


def _build_mission(req: AiProposeRequest) -> Mission:
    return Mission(
        mission_id=req.mission_id or new_ulid(),
        spacecraft_id=req.spacecraft_id,
        goal=MissionGoal(objective=req.objective, target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=req.min_battery_soc),
        created_at=utc_now_iso(),
    )


def _current_state_and_version(twin_service: TwinService, spacecraft_id: str):
    if not twin_service.has_twin(spacecraft_id):
        twin_service.engine_for(spacecraft_id)
    twin = twin_service.current(spacecraft_id)
    return twin.state.clone(), twin.version


@router.get("/agent-card", response_model=dict[str, Any])
def get_agent_card(ai: AiService = Depends(get_ai_service)) -> dict[str, Any]:
    """Return the Mission Reasoning Agent's AgentCard (always proposal-only)."""
    agent = MissionReasoningAgent()
    card = agent.card(allowed_tools=ai._broker.allowed_tool_names())
    return card.model_dump(mode="json")


@router.post("/context", response_model=AiContext)
def assemble_ai_context(
    req: AiProposeRequest,
    twin_service: TwinService = Depends(get_twin_service),
    ai: AiService = Depends(get_ai_service),
) -> AiContext:
    """Assemble a read-only, provenance-tagged AiContext from the Digital Twin."""
    state, version = _current_state_and_version(twin_service, req.spacecraft_id)
    mission = _build_mission(req)
    return ai.assemble_context(
        state=state,
        mission=mission,
        state_version=version,
        trigger=req.trigger,
    )


@router.post("/propose", response_model=AiProposeResponse)
def generate_proposal(
    req: AiProposeRequest,
    twin_service: TwinService = Depends(get_twin_service),
    app: Application = Depends(get_application),
    ai: AiService = Depends(get_ai_service),
    session: Session = Depends(get_db),
) -> AiProposeResponse:
    """Run the Mission Reasoning Agent and validate its DecisionProposal via ExecutionGate."""
    state, version = _current_state_and_version(twin_service, req.spacecraft_id)
    mission = _build_mission(req)
    runtime = app.build_runtime(mission_id=mission.mission_id, session=session, persist=True)

    runtime.bus.emit(
        EventType.AGENT_ACTIVATED,
        subsystem=EventSubsystem.AGENT_RUNTIME,
        component="agent.mission_reasoning",
        mission_id=mission.mission_id,
        severity=EventSeverity.INFO,
        payload={"agent_id": "agent.mission_reasoning", "trigger": req.trigger.value},
    )

    executor_card = app.agents.cards()[0] if app.agents.cards() else None
    context, proposal, trace = ai.propose(
        state=state,
        mission=mission,
        gate=runtime.gate,
        tool_ctx=runtime.ctx,
        agent_card=executor_card,
        state_version=version,
        trigger=req.trigger,
    )
    proposal = ApprovalService.persist_proposal(session, proposal)
    ai.proposals[proposal.proposal_id] = proposal

    runtime.bus.emit(
        EventType.PLAN_CREATED,
        subsystem=EventSubsystem.PLANNER,
        component="agent.mission_reasoning",
        mission_id=mission.mission_id,
        severity=EventSeverity.INFO,
        payload={
            "proposal_id": proposal.proposal_id,
            "validation_status": proposal.validation_status.value,
            "safety_status": proposal.safety_status.value,
            "proposed_action_count": len(proposal.proposed_actions),
            "fallback_used": trace.fallback_used,
        },
    )
    return AiProposeResponse(context=context, proposal=proposal, trace=trace)


@router.get("/proposals", response_model=list[DecisionProposal])
def list_proposals(ai: AiService = Depends(get_ai_service)) -> list[DecisionProposal]:
    """Return recorded DecisionProposals, newest first."""
    return ai.list_proposals()


@router.get("/proposals/{proposal_id}", response_model=DecisionProposal)
def get_proposal(
    proposal_id: str,
    ai: AiService = Depends(get_ai_service),
) -> DecisionProposal:
    proposal = ai.get_proposal(proposal_id)
    if proposal is None:
        raise HTTPException(status_code=404, detail=f"proposal '{proposal_id}' not found")
    return proposal


@router.get("/traces", response_model=list[AiRunTrace])
def list_traces(ai: AiService = Depends(get_ai_service)) -> list[AiRunTrace]:
    """Return append-only AI run traces, newest first."""
    return ai.list_traces()
