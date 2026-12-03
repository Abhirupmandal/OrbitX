"""Tests for the lightweight deterministic simulator.

Covers the public ``SimulationService`` contract (docs/SIMULATION_INTERFACE.md §4):
isolation (the authoritative state is never mutated), determinism (identical
inputs -> identical outputs), action application through the shared tool
registry, fault injection, constraint detection, and fail-closed behaviour for
unknown tools and malformed state.
"""
from __future__ import annotations

import pytest

from app.application.scenarios import nominal_observation_seed
from app.domain.enums import SimulationStatus
from app.domain.simulation import FaultSpec, SimulatedAction, SimulationRequest
from app.domain.spacecraft import SpacecraftState
from app.simulation import engine
from app.simulation.service import SimulationService
from app.tools.registry import ToolRegistry


@pytest.fixture()
def initial_state() -> SpacecraftState:
    return nominal_observation_seed().spacecraft


@pytest.fixture()
def service(settings) -> SimulationService:
    return SimulationService(registry=ToolRegistry(), settings=settings)


# --------------------------------------------------------------------------- #
# Basic contract
# --------------------------------------------------------------------------- #
def test_run_simulation_completes_and_is_synthetic(service, initial_state) -> None:
    result = service.run_simulation(initial_state, horizon_s=120.0, step_s=10.0)
    assert result.status == SimulationStatus.COMPLETED
    assert result.ok is True
    assert result.synthetic is True  # AGENTS.md: synthetic data must be labelled
    assert result.predicted_states, "a trajectory must be produced"


def test_run_simulation_never_mutates_initial_state(service, initial_state) -> None:
    before = initial_state.model_dump(mode="json")
    service.run_simulation(
        initial_state,
        tool_name="point_spacecraft",
        parameters={"target_id": "T1"},
        horizon_s=120.0,
        step_s=10.0,
    )
    assert initial_state.model_dump(mode="json") == before
    assert initial_state.attitude.pointing_target == "nadir"


def test_simulated_action_is_applied_through_registry(service, initial_state) -> None:
    result = service.run_simulation(
        initial_state,
        tool_name="point_spacecraft",
        parameters={"target_id": "T1"},
        horizon_s=60.0,
        step_s=10.0,
    )
    actions = [o for o in result.action_outcomes if o.get("kind") == "action"]
    assert len(actions) == 1
    assert actions[0]["tool_name"] == "point_spacecraft"
    assert actions[0]["applied"] is True


def test_unknown_tool_fails_closed_without_raising(service, initial_state) -> None:
    result = service.run_simulation(
        initial_state,
        tool_name="no_such_tool",
        parameters={},
        horizon_s=30.0,
        step_s=10.0,
    )
    assert result.status == SimulationStatus.COMPLETED
    actions = [o for o in result.action_outcomes if o.get("kind") == "action"]
    assert actions and actions[0]["applied"] is False
    assert actions[0]["reason"] == "UNKNOWN_TOOL"


def test_failed_action_does_not_break_the_run(service, initial_state) -> None:
    # capture_image requires pointing first, so it must fail closed in isolation.
    result = service.run_simulation(
        initial_state,
        tool_name="capture_image",
        parameters={"target_id": "T1"},
        horizon_s=30.0,
        step_s=10.0,
    )
    assert result.status == SimulationStatus.COMPLETED
    actions = [o for o in result.action_outcomes if o.get("kind") == "action"]
    assert actions[0]["applied"] is False


# --------------------------------------------------------------------------- #
# Determinism
# --------------------------------------------------------------------------- #
def test_simulation_is_deterministic(service, initial_state) -> None:
    kwargs = dict(
        tool_name="point_spacecraft",
        parameters={"target_id": "T1"},
        horizon_s=120.0,
        step_s=10.0,
        seed=1,
    )
    first = service.run_simulation(initial_state, **kwargs)
    second = service.run_simulation(initial_state, **kwargs)
    assert first.predicted_states == second.predicted_states
    assert first.predicted_final_state == second.predicted_final_state
    assert first.safety_metrics == second.safety_metrics


# --------------------------------------------------------------------------- #
# Faults and constraints
# --------------------------------------------------------------------------- #
def test_low_battery_fault_produces_emergency_violation(service, initial_state) -> None:
    fault = FaultSpec(fault_type="LOW_BATTERY", onset_s=0.0, parameters={"soc": 0.05})
    result = service.run_simulation(
        initial_state, faults=[fault], horizon_s=60.0, step_s=10.0
    )
    assert result.status == SimulationStatus.COMPLETED
    constraints = {v.constraint for v in result.constraint_violations}
    assert "battery_soc_emergency" in constraints
    assert result.safety_metrics["min_battery_soc"] < 0.15
    assert result.mission_success_prediction is False


def test_thermal_overheat_fault_breaches_thermal_limit(service, initial_state) -> None:
    fault = FaultSpec(fault_type="THERMAL_OVERHEAT", onset_s=0.0, parameters={"factor": 1.2})
    result = service.run_simulation(
        initial_state, faults=[fault], horizon_s=30.0, step_s=10.0
    )
    constraints = {v.constraint for v in result.constraint_violations}
    assert "thermal_limit" in constraints


def test_fault_ordering_is_deterministic(service, initial_state) -> None:
    faults = [
        FaultSpec(fault_type="POWER_GENERATION_DROP", onset_s=20.0, parameters={"factor": 0.5}),
        FaultSpec(fault_type="LOW_BATTERY", onset_s=10.0, parameters={"soc": 0.40}),
    ]
    result = service.run_simulation(
        initial_state, faults=faults, horizon_s=60.0, step_s=10.0
    )
    fault_events = [o for o in result.action_outcomes if o.get("kind") == "fault"]
    onsets = [o["at_s"] for o in fault_events]
    assert onsets == sorted(onsets)


# --------------------------------------------------------------------------- #
# Multiple actions and safe mode
# --------------------------------------------------------------------------- #
def test_multi_action_timeline_points_then_captures(service, initial_state) -> None:
    actions = [
        SimulatedAction(index=0, tool_name="point_spacecraft", parameters={"target_id": "T1"}, apply_at_s=0.0),
        SimulatedAction(index=1, tool_name="capture_image", parameters={"target_id": "T1"}, apply_at_s=20.0),
    ]
    result = service.run_simulation(
        initial_state, actions=actions, horizon_s=120.0, step_s=10.0
    )
    applied = [o for o in result.action_outcomes if o.get("kind") == "action" and o.get("applied")]
    assert len(applied) == 2
    assert result.mission_success_prediction is True


def test_invalid_initial_state_fails_closed() -> None:
    """A malformed serialized state is rejected by the engine, not raised.

    ``SimulationService.run_simulation`` intentionally takes a ``SpacecraftState``
    object, so the malformed-input boundary lives at the lower-level engine,
    which receives the serialized dict inside a ``SimulationRequest``. The engine
    must fail *closed* with a structured ``FAILED`` result (never an
    ``AttributeError`` or other uncontrolled exception).
    """
    bad = nominal_observation_seed().spacecraft.model_dump(mode="json")
    bad["power"]["battery_soc"] = 5.0  # out of the [0, 1] contract

    request = SimulationRequest(simulation_id="sim-bad-state", initial_state=bad)
    result = engine.predict(request)

    assert result.status == SimulationStatus.FAILED
    assert result.ok is False
    assert result.error is not None
    assert result.error["code"] == "INVALID_INITIAL_STATE"


def test_invalid_simulation_request_is_rejected_by_pydantic() -> None:
    """A structurally invalid request never reaches the simulator at all."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        # horizon_s must be > 0; a zero horizon is a contract violation.
        SimulationRequest(simulation_id="sim-bad-horizon", initial_state={}, horizon_s=0.0)
