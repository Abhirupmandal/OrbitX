"""Simulation endpoints.

Both endpoints are *read-only*: they never execute an action and never mutate
authoritative state. ``/simulation/run`` predicts an action's effects in the
lightweight deterministic simulator; ``/simulation/validate`` dry-runs the
Execution Gate (schema -> permission -> constraint -> policy -> simulation ->
verification) and returns the gate record.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import ValidationError

from app.api.dependencies import get_application
from app.api.schemas import SimulateRequest, ValidateActionRequest
from app.application.container import Application
from app.domain.action import GateResult, ProposedAction
from app.domain.simulation import SimulationResult
from app.domain.spacecraft import SpacecraftState
from app.platform.errors import ValidationFailure
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid

router = APIRouter(prefix="/simulation", tags=["simulation"])


def _parse_state(payload: dict) -> SpacecraftState:
    try:
        return SpacecraftState.model_validate(payload)
    except ValidationError as exc:
        raise ValidationFailure(
            "invalid spacecraft state payload",
            details={"errors": exc.errors(include_url=False)},
        ) from exc


@router.post("/run", response_model=SimulationResult)
def run_simulation(
    request: SimulateRequest,
    app: Application = Depends(get_application),
) -> SimulationResult:
    """Run a deterministic prediction for an (optional) candidate action."""
    state = _parse_state(request.state)
    runtime = app.build_runtime(mission_id=request.mission_id, persist=False)
    return runtime.simulation.run_simulation(
        state,
        tool_name=request.tool_name,
        parameters=request.parameters,
        horizon_s=request.horizon_s,
        step_s=request.step_s,
        mission_id=request.mission_id,
        seed=request.seed,
    )


@router.post("/validate", response_model=GateResult)
def validate_action(
    request: ValidateActionRequest,
    app: Application = Depends(get_application),
) -> GateResult:
    """Dry-run an action through the Execution Gate without executing it."""
    state = _parse_state(request.state)
    if not app.registry.has(request.tool_name):
        raise ValidationFailure(f"unknown tool '{request.tool_name}'", details={"tool_name": request.tool_name})
    spec = app.registry.get(request.tool_name)
    runtime = app.build_runtime(mission_id=request.mission_id, persist=False)
    proposal = ProposedAction(
        action_id=new_ulid(),
        mission_id=request.mission_id,
        spacecraft_id=state.spacecraft_id,
        requesting_agent=request.requesting_agent,
        tool_name=request.tool_name,
        parameters=request.parameters,
        risk_class=spec.risk_class,
        rationale=request.rationale,
        timestamp=utc_now_iso(),
    )
    # Resolve the caller's agent card so permission/risk stages are evaluated
    # honestly. There is deliberately no "system" escape hatch: an unknown agent
    # yields ``None`` and the gate denies at the permission stage (fail closed).
    agent = app.agents.get(request.requesting_agent)
    outcome = runtime.gate.evaluate_only(proposal, state, agent_card=agent.card if agent else None)
    return outcome.gate
