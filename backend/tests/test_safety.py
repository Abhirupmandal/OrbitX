"""Tests for the safety layer: gate stages, policies, permissions, verification, and the
deterministic safe-mode latch.

The Execution Gate is the only path from intent to effect, so these tests assert both the
happy path and, more importantly, that every failure mode *fails closed* at the correct
stage with nothing executed.
"""
from __future__ import annotations

import pytest

from app.application.scenarios import (
    fault_recovery_seed,
    low_battery_observation_seed,
    nominal_observation_seed,
)
from app.domain.action import ProposedAction
from app.domain.enums import (
    GateDecision,
    GateStage,
    OperatingMode,
    PayloadMode,
    RiskClass,
    SimulationStatus,
    TargetStatus,
)
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.simulation import ConstraintViolation, SimulationResult
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.safety.circuit_breaker import CircuitBreaker
from app.safety.gate import ExecutionGate
from app.safety.permissions import evaluate_permission
from app.safety.policies import (
    ActionBudgetPolicy,
    BatteryFloorPolicy,
    PayloadAvailabilityPolicy,
    PolicyContext,
    SafeModePolicy,
    TargetVisibilityPolicy,
    ThermalLimitPolicy,
    default_policies,
)
from app.safety.verification import verify_simulation


# --------------------------------------------------------------------------- #
# Helpers / fixtures
# --------------------------------------------------------------------------- #
def _proposal(
    tool_name: str,
    *,
    spacecraft_id: str = "SC-1",
    risk_class: RiskClass = RiskClass.STATE_CHANGING,
    parameters: dict | None = None,
    mission_id: str | None = None,
    requires_human_approval: bool = False,
) -> ProposedAction:
    return ProposedAction(
        action_id=new_ulid(),
        mission_id=mission_id,
        spacecraft_id=spacecraft_id,
        requesting_agent="agent.mission",
        tool_name=tool_name,
        parameters=parameters or {},
        risk_class=risk_class,
        requires_human_approval=requires_human_approval,
        timestamp=utc_now_iso(),
    )


def _mission(spacecraft_id: str = "SC-1", **constraints) -> Mission:
    return Mission(
        mission_id=new_ulid(),
        goal=MissionGoal(objective="test observation", target_id="T1"),
        constraints=MissionConstraints(**constraints) if constraints else MissionConstraints(),
        spacecraft_id=spacecraft_id,
        created_at=utc_now_iso(),
    )


def _sim(**overrides) -> SimulationResult:
    base: dict = {
        "simulation_id": new_ulid(),
        "status": SimulationStatus.COMPLETED,
        "synthetic": True,
        "safety_metrics": {"min_battery_soc": 0.8, "max_temperature_k": 300.0},
        "constraint_violations": [],
        "mission_success_prediction": True,
    }
    base.update(overrides)
    return SimulationResult(**base)


@pytest.fixture()
def runtime(app):
    """A fully wired, non-persistent mission runtime."""
    return app.build_runtime(persist=False)


@pytest.fixture()
def state():
    return nominal_observation_seed().spacecraft


@pytest.fixture()
def mission_card(app):
    return app.agents.get("agent.mission").card


@pytest.fixture()
def orbit_card(app):
    return app.agents.get("agent.orbit").card


# --------------------------------------------------------------------------- #
# Gate stage ordering and fail-closed behaviour
# --------------------------------------------------------------------------- #
def test_unknown_tool_rejected_at_schema(runtime, state, mission_card) -> None:
    proposal = _proposal("no_such_tool", risk_class=RiskClass.READ)
    outcome = runtime.gate.evaluate_only(proposal, state, agent_card=mission_card)
    assert outcome.gate.decision == GateDecision.REJECTED
    assert outcome.gate.rejected_stage == GateStage.SCHEMA
    assert outcome.execution is not None and outcome.execution.executed is False


def test_missing_agent_card_rejected_at_permission(runtime, state) -> None:
    proposal = _proposal("get_spacecraft_state", risk_class=RiskClass.READ)
    outcome = runtime.gate.evaluate_only(proposal, state, agent_card=None)
    assert outcome.gate.decision == GateDecision.REJECTED
    assert outcome.gate.rejected_stage == GateStage.PERMISSION


def test_disallowed_tool_rejected_at_permission(runtime, state, orbit_card) -> None:
    # The orbit agent may not call a state-changing tool.
    proposal = _proposal("point_spacecraft", parameters={"target_id": "T1"})
    outcome = runtime.gate.evaluate_only(proposal, state, agent_card=orbit_card)
    assert outcome.gate.decision == GateDecision.REJECTED
    assert outcome.gate.rejected_stage == GateStage.PERMISSION


def test_mission_spacecraft_mismatch_rejected_at_constraint(runtime, state, mission_card) -> None:
    proposal = _proposal("point_spacecraft", parameters={"target_id": "T1"})
    outcome = runtime.gate.evaluate_only(
        proposal, state, agent_card=mission_card, mission=_mission("SC-OTHER")
    )
    assert outcome.gate.rejected_stage == GateStage.CONSTRAINT


def test_action_budget_exhausted_rejected_at_constraint(runtime, state, mission_card) -> None:
    mission = _mission("SC-1", max_actions=2)
    proposal = _proposal(
        "point_spacecraft", parameters={"target_id": "T1"}, mission_id=mission.mission_id
    )
    outcome = runtime.gate.evaluate_only(
        proposal, state, agent_card=mission_card, mission=mission, actions_so_far=2
    )
    assert outcome.gate.rejected_stage == GateStage.CONSTRAINT
    assert "budget" in (outcome.gate.rejected_reason or "")


def test_battery_floor_policy_rejects_state_change(runtime, mission_card) -> None:
    low_state = low_battery_observation_seed().spacecraft  # soc 0.25 < 0.30
    proposal = _proposal("point_spacecraft", parameters={"target_id": "T1"})
    outcome = runtime.gate.evaluate_only(proposal, low_state, agent_card=mission_card)
    assert outcome.gate.rejected_stage == GateStage.POLICY
    policy_check = outcome.gate.check(GateStage.POLICY)
    assert policy_check is not None and policy_check.detail["policy"] == "battery_floor"


def test_safe_mode_policy_rejects_state_change(runtime, state, mission_card) -> None:
    safe_state = state.clone()
    safe_state.mode = OperatingMode.SAFE
    proposal = _proposal("point_spacecraft", parameters={"target_id": "T1"})
    outcome = runtime.gate.evaluate_only(proposal, safe_state, agent_card=mission_card)
    assert outcome.gate.rejected_stage == GateStage.POLICY
    assert outcome.gate.check(GateStage.POLICY).detail["policy"] == "safe_mode"


def test_read_only_fast_path_skips_simulation(runtime, state, mission_card) -> None:
    proposal = _proposal("get_spacecraft_state", risk_class=RiskClass.READ)
    outcome = runtime.gate.evaluate_only(
        proposal, state, agent_card=mission_card, mission=_mission()
    )
    assert outcome.gate.decision == GateDecision.APPROVED
    # Read-only actions cannot affect authoritative state, so stages 5 and 6 never run.
    assert outcome.gate.check(GateStage.SIMULATION) is None
    assert outcome.gate.check(GateStage.VERIFICATION) is None


def test_full_pipeline_approves_and_executes(runtime, state, mission_card) -> None:
    mission = _mission("SC-1")
    proposal = _proposal(
        "point_spacecraft", parameters={"target_id": "T1"}, mission_id=mission.mission_id
    )
    outcome = runtime.gate.submit(proposal, state, agent_card=mission_card, mission=mission)
    assert outcome.gate.decision == GateDecision.APPROVED
    assert outcome.gate.check(GateStage.SIMULATION).passed is True
    assert outcome.gate.check(GateStage.VERIFICATION).passed is True
    assert outcome.execution is not None
    assert outcome.execution.executed is True
    # The authoritative state handed in is never mutated.
    assert state.attitude.pointing_target == "nadir"
    assert outcome.execution.output["state"]["attitude"]["pointing_target"] == "target:T1"


def test_high_risk_requires_human_approval(app, state, mission_card) -> None:
    runtime = app.build_runtime(persist=False, human_approval_enabled=True)
    proposal = _proposal(
        "point_spacecraft",
        parameters={"target_id": "T1"},
        # HIGH_RISK is not the tool's declared class, so this is rejected earlier by the
        # risk-mismatch check. Instead exercise the approval path via the explicit flag.
        risk_class=RiskClass.STATE_CHANGING,
        requires_human_approval=True,
    )
    outcome = runtime.gate.evaluate_only(proposal, state, agent_card=mission_card)
    assert outcome.gate.decision == GateDecision.PENDING_HUMAN
    assert outcome.gate.human_approval_required is True
    assert outcome.execution is not None and outcome.execution.executed is False


def test_policy_exception_fails_closed(state, mission_card, settings) -> None:
    from app.tools.registry import ToolRegistry

    class _Boom:
        name = "boom"

        def evaluate(self, ctx):  # noqa: ANN001, ANN201
            raise RuntimeError("policy exploded")

    gate = ExecutionGate(
        registry=ToolRegistry(),
        simulation=None,  # never reached: policy failure short-circuits
        policies=[_Boom()],
        settings=settings,
    )
    proposal = _proposal("get_spacecraft_state", risk_class=RiskClass.READ)
    outcome = gate.evaluate_only(proposal, state, agent_card=mission_card)
    assert outcome.gate.decision == GateDecision.REJECTED
    assert outcome.gate.rejected_stage == GateStage.POLICY
    assert "policy raised" in (outcome.gate.rejected_reason or "")


# --------------------------------------------------------------------------- #
# Deterministic safe-mode latch
# --------------------------------------------------------------------------- #
def test_breaker_trip_reason_detects_low_battery(state) -> None:
    breaker = CircuitBreaker(emergency_battery_soc=0.15)
    low = fault_recovery_seed().spacecraft  # soc 0.12
    assert breaker.trip_reason_for(state) is None
    assert breaker.trip_reason_for(low) is not None


def test_breaker_observe_latches_and_is_idempotent(state) -> None:
    breaker = CircuitBreaker(emergency_battery_soc=0.15)
    low = fault_recovery_seed().spacecraft
    assert breaker.observe(low) is True  # newly tripped
    assert breaker.latched is True
    assert breaker.observe(low) is False  # already latched with the same reason
    assert breaker.should_enter_safe_mode(state) is True  # latch persists


def test_breaker_reset_clears_latch() -> None:
    breaker = CircuitBreaker(emergency_battery_soc=0.15)
    breaker.latched = True
    breaker.trip_reason = "x"
    breaker.reset()
    assert breaker.latched is False
    assert breaker.trip_reason is None


def test_latched_breaker_halts_all_actions(runtime, state, mission_card) -> None:
    runtime.breaker.latched = True
    runtime.breaker.trip_reason = "test latch"
    proposal = _proposal("get_spacecraft_state", risk_class=RiskClass.READ)
    outcome = runtime.gate.evaluate_only(proposal, state, agent_card=mission_card)
    assert outcome.gate.decision == GateDecision.REJECTED
    assert outcome.gate.rejected_stage == GateStage.CONSTRAINT
    assert "latched" in (outcome.gate.rejected_reason or "")


def test_emergency_battery_latches_breaker_via_gate(runtime, mission_card) -> None:
    low = fault_recovery_seed().spacecraft  # soc 0.12 <= emergency floor
    proposal = _proposal("point_spacecraft", parameters={"target_id": "T1"})
    outcome = runtime.gate.evaluate_only(proposal, low, agent_card=mission_card)
    assert outcome.gate.rejected_stage == GateStage.CONSTRAINT
    assert runtime.breaker.latched is True


# --------------------------------------------------------------------------- #
# Permission helper
# --------------------------------------------------------------------------- #
def test_permission_none_card_denied() -> None:
    outcome = evaluate_permission(
        agent_card=None, tool_name="get_spacecraft_state", risk_class=RiskClass.READ
    )
    assert outcome.passed is False


def test_permission_disallowed_tool_denied(orbit_card) -> None:
    outcome = evaluate_permission(
        agent_card=orbit_card, tool_name="capture_image", risk_class=RiskClass.STATE_CHANGING
    )
    assert outcome.passed is False


def test_permission_risk_ceiling_denied(app) -> None:
    card = app.agents.get("agent.orbit").card  # ceiling READ
    outcome = evaluate_permission(
        agent_card=card, tool_name="capture_image", risk_class=RiskClass.STATE_CHANGING
    )
    assert outcome.passed is False


# --------------------------------------------------------------------------- #
# Individual policies
# --------------------------------------------------------------------------- #
def _ctx(proposal: ProposedAction, state, **kw) -> PolicyContext:
    return PolicyContext(proposal=proposal, state=state, **kw)


def test_battery_floor_policy(state) -> None:
    assert BatteryFloorPolicy().evaluate(_ctx(_proposal("point_spacecraft"), state)).passed
    low = low_battery_observation_seed().spacecraft
    result = BatteryFloorPolicy().evaluate(_ctx(_proposal("point_spacecraft"), low))
    assert result.passed is False
    # Read-only actions are always permitted regardless of battery.
    read = _proposal("get_spacecraft_state", risk_class=RiskClass.READ)
    assert BatteryFloorPolicy().evaluate(_ctx(read, low)).passed


def test_thermal_limit_policy(state) -> None:
    hot = state.clone()
    hot.thermal.temperature_k = hot.thermal.limit_k
    result = ThermalLimitPolicy().evaluate(_ctx(_proposal("point_spacecraft"), hot))
    assert result.passed is False


def test_safe_mode_policy(state) -> None:
    safe = state.clone()
    safe.mode = OperatingMode.SAFE
    assert SafeModePolicy().evaluate(_ctx(_proposal("point_spacecraft"), safe)).passed is False
    read = _proposal("get_spacecraft_state", risk_class=RiskClass.READ)
    assert SafeModePolicy().evaluate(_ctx(read, safe)).passed is True


def test_payload_availability_policy(state) -> None:
    fault = state.clone()
    fault.payload.mode = PayloadMode.FAULT
    fault.payload.imaging_capable = False
    proposal = _proposal("capture_image", parameters={"target_id": "T1"})
    assert PayloadAvailabilityPolicy().evaluate(_ctx(proposal, fault)).passed is False


def test_target_visibility_policy_unknown_target(state) -> None:
    proposal = _proposal("capture_image", parameters={"target_id": "NOPE"})
    assert TargetVisibilityPolicy().evaluate(_ctx(proposal, state)).passed is False


def test_target_visibility_policy_payload_not_visible(state) -> None:
    blocked = state.clone()
    blocked.payload.target_status = TargetStatus.NOT_VISIBLE
    proposal = _proposal("capture_image", parameters={"target_id": "T1"})
    assert TargetVisibilityPolicy().evaluate(_ctx(proposal, blocked)).passed is False


def test_action_budget_policy() -> None:
    mission = _mission("SC-1", max_actions=2)
    proposal = _proposal("point_spacecraft")
    result = ActionBudgetPolicy().evaluate(
        _ctx(proposal, nominal_observation_seed().spacecraft, mission=mission, actions_so_far=2)
    )
    assert result.passed is False
    # Without a mission there is no budget to enforce.
    assert ActionBudgetPolicy().evaluate(
        _ctx(proposal, nominal_observation_seed().spacecraft)
    ).passed


def test_default_policy_order() -> None:
    assert [p.name for p in default_policies()] == [
        "safe_mode",
        "thermal_limit",
        "battery_floor",
        "payload_availability",
        "target_visibility",
        "action_budget",
    ]


# --------------------------------------------------------------------------- #
# Verification
# --------------------------------------------------------------------------- #
def _vproposal() -> ProposedAction:
    return _proposal("point_spacecraft", parameters={"target_id": "T1"})


def test_verify_missing_simulation_fails(state) -> None:
    check = verify_simulation(
        proposal=_vproposal(),
        simulation=None,
        state=state,
        mission=None,
        emergency_battery_soc=0.15,
    )
    assert check.passed is False


def test_verify_incomplete_simulation_fails(state) -> None:
    check = verify_simulation(
        proposal=_vproposal(),
        simulation=_sim(status=SimulationStatus.FAILED),
        state=state,
        mission=None,
        emergency_battery_soc=0.15,
    )
    assert check.passed is False


def test_verify_emergency_battery_violation_fails(state) -> None:
    violation = ConstraintViolation(
        constraint="battery_soc_emergency", value=0.10, limit=0.15, at_s=20.0
    )
    check = verify_simulation(
        proposal=_vproposal(),
        simulation=_sim(constraint_violations=[violation]),
        state=state,
        mission=None,
        emergency_battery_soc=0.15,
    )
    assert check.passed is False


def test_verify_mission_floor_violation_fails(state) -> None:
    mission = _mission("SC-1", min_battery_soc=0.30)
    check = verify_simulation(
        proposal=_vproposal(),
        simulation=_sim(safety_metrics={"min_battery_soc": 0.20, "max_temperature_k": 300.0}),
        state=state,
        mission=mission,
        emergency_battery_soc=0.15,
    )
    assert check.passed is False


def test_verify_non_synthetic_result_fails(state) -> None:
    check = verify_simulation(
        proposal=_vproposal(),
        simulation=_sim(synthetic=False),
        state=state,
        mission=None,
        emergency_battery_soc=0.15,
    )
    assert check.passed is False


def test_verify_successful_prediction_passes(state) -> None:
    check = verify_simulation(
        proposal=_vproposal(),
        simulation=_sim(),
        state=state,
        mission=_mission("SC-1"),
        emergency_battery_soc=0.15,
    )
    assert check.passed is True
