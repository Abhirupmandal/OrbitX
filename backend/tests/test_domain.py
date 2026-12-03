"""Unit tests for canonical domain models."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.action import ProposedAction
from app.domain.enums import GateStage, RiskClass
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.spacecraft import SpacecraftState


def test_proposed_action_inert_defaults() -> None:
    action = ProposedAction(
        action_id="a1",
        mission_id="m1",
        spacecraft_id="sc-1",
        requesting_agent="agent.mission",
        tool_name="point_spacecraft",
        parameters={"target_id": "T1"},
        risk_class=RiskClass.STATE_CHANGING,
        rationale="test",
        timestamp="2026-01-01T00:00:00Z",
    )
    assert action.expected_effects == []
    assert action.requires_human_approval is False
    assert action.confidence is None
    # extra fields are forbidden
    with pytest.raises(ValidationError):
        ProposedAction(  # type: ignore[call-arg]
            action_id="a1",
            spacecraft_id="sc-1",
            requesting_agent="x",
            tool_name="t",
            timestamp="2026-01-01T00:00:00Z",
            extra_field=1,
        )


def test_spacecraft_clone_is_deep() -> None:
    from app.application.scenarios import nominal_observation_seed

    state = nominal_observation_seed().spacecraft
    clone = state.clone()
    assert clone is not state
    clone.power.battery_soc = 0.5
    assert state.power.battery_soc != 0.5


def test_spacecraft_model_dump_roundtrip() -> None:
    from app.application.scenarios import nominal_observation_seed

    state = nominal_observation_seed().spacecraft
    data = state.model_dump(mode="json")
    rebuilt = SpacecraftState.model_validate(data)
    assert rebuilt == state


def test_mission_model() -> None:
    mission = Mission(
        mission_id="m1",
        mission_type="OBSERVE_TARGET",
        goal=MissionGoal(objective="capture", target_id="T1", success_criteria=["capture_image"]),
        constraints=MissionConstraints(max_duration_s=600.0, min_battery_soc=0.3, require_target_visibility=True),
        spacecraft_id="sc-1",
        priority="HIGH",
        created_at="2026-01-01T00:00:00Z",
    )
    assert mission.goal.target_id == "T1"
    assert mission.constraints.max_duration_s == 600.0
    assert mission.status.value == "CREATED"


def test_gate_result_check_lookup() -> None:
    from app.domain.action import GateResult, SafetyCheck

    gate = GateResult(
        action_id="a1",
        decision="APPROVED",
        checks=[
            SafetyCheck(stage=GateStage.SCHEMA, passed=True),
            SafetyCheck(stage=GateStage.POLICY, passed=True),
        ],
    )
    assert gate.check(GateStage.POLICY) is not None
    assert gate.check(GateStage.SIMULATION) is None
    assert gate.check(GateStage.POLICY).reason == ""  # type: ignore[union-attr]
