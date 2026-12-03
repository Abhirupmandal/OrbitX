"""Tests for the tool catalog and the tool runtime (backend/app/tools)."""
from __future__ import annotations

import pytest

from app.application.scenarios import nominal_observation_seed
from app.domain.enums import RiskClass, TargetStatus
from app.platform.errors import NotFoundError, ValidationFailure
from app.simulation.targets import TARGETS
from app.tools.contracts import ToolContext
from app.tools.registry import PermissionDenied, ToolRegistry

_READ_TOOLS = {
    "get_spacecraft_state",
    "propagate_orbit",
    "check_target_visibility",
    "calculate_power",
    "simulate_action",
    "validate_action",
}


@pytest.fixture()
def state():
    return nominal_observation_seed().spacecraft


@pytest.fixture()
def ctx() -> ToolContext:
    return ToolContext(targets=dict(TARGETS))


@pytest.fixture()
def reg() -> ToolRegistry:
    return ToolRegistry()


# --------------------------------------------------------------------------- #
# Catalog shape
# --------------------------------------------------------------------------- #
def test_catalog_has_exactly_eight_tools(reg: ToolRegistry) -> None:
    assert reg.names() == [
        "calculate_power",
        "capture_image",
        "check_target_visibility",
        "get_spacecraft_state",
        "point_spacecraft",
        "propagate_orbit",
        "simulate_action",
        "validate_action",
    ]


def test_risk_classification_and_read_only_flag(reg: ToolRegistry) -> None:
    by_name = {s.name: s for s in reg.specs()}
    for name in sorted(_READ_TOOLS):
        assert by_name[name].risk_class == RiskClass.READ
        assert by_name[name].read_only is True
    assert by_name["point_spacecraft"].risk_class == RiskClass.STATE_CHANGING
    assert by_name["point_spacecraft"].read_only is False
    assert by_name["capture_image"].risk_class == RiskClass.STATE_CHANGING
    assert by_name["capture_image"].read_only is False


def test_schemas_exist_for_every_tool(reg: ToolRegistry) -> None:
    schemas = reg.all_schemas()
    assert set(schemas) == set(reg.names())
    for name, schema in schemas.items():
        assert schema["type"] == "object"


# --------------------------------------------------------------------------- #
# Fail-closed registry behaviour
# --------------------------------------------------------------------------- #
def test_unknown_tool_raises_not_found(reg: ToolRegistry, state, ctx: ToolContext) -> None:
    with pytest.raises(NotFoundError):
        reg.execute("no_such_tool", {}, state, ctx)
    assert not reg.has("no_such_tool")


def test_invalid_parameters_raise_validation_failure(
    reg: ToolRegistry, state, ctx: ToolContext
) -> None:
    # point_spacecraft requires a target_id.
    with pytest.raises(ValidationFailure):
        reg.execute("point_spacecraft", {}, state, ctx)
    # propagate_orbit requires duration_s > 0.
    with pytest.raises(ValidationFailure):
        reg.execute("propagate_orbit", {"duration_s": 0}, state, ctx)


# --------------------------------------------------------------------------- #
# READ tools
# --------------------------------------------------------------------------- #
def test_get_state_is_read_only(reg: ToolRegistry, state, ctx: ToolContext) -> None:
    result = reg.execute("get_spacecraft_state", {}, state, ctx)
    assert result.success
    assert result.output["spacecraft_id"] == state.spacecraft_id
    assert result.state_changed is False
    assert result.state == state


def test_propagate_orbit_predicts_without_mutating(
    reg: ToolRegistry, state, ctx: ToolContext
) -> None:
    original_phase = state.orbit.phase_rad
    result = reg.execute("propagate_orbit", {"duration_s": 120.0}, state, ctx)
    assert result.success
    assert result.output["synthetic"] is True
    assert result.output["predicted_phase_rad"] > original_phase
    assert state.orbit.phase_rad == original_phase  # authoritative state untouched
    assert result.state_changed is False


def test_check_visibility_known_target(reg: ToolRegistry, state, ctx: ToolContext) -> None:
    result = reg.execute("check_target_visibility", {"target_id": "T1"}, state, ctx)
    assert result.success
    assert result.output["target_id"] == "T1"
    assert result.output["visible"] is True
    assert result.output["synthetic"] is True


def test_check_visibility_unknown_target_fails_closed(
    reg: ToolRegistry, state, ctx: ToolContext
) -> None:
    result = reg.execute("check_target_visibility", {"target_id": "NOPE"}, state, ctx)
    assert result.success is False
    assert result.output["visible"] is False
    assert result.output["known"] is False
    assert result.error["code"] == "UNKNOWN_TARGET"


def test_calculate_power_predicts_budget(reg: ToolRegistry, state, ctx: ToolContext) -> None:
    result = reg.execute(
        "calculate_power", {"duration_s": 120.0, "mode": "NOMINAL"}, state, ctx
    )
    assert result.success
    assert result.output["operational_floor"] == 0.30
    assert result.output["meets_operational_floor"] is True
    assert result.output["synthetic"] is True
    assert result.state_changed is False


# --------------------------------------------------------------------------- #
# STATE_CHANGING tools
# --------------------------------------------------------------------------- #
def test_point_spacecraft_changes_only_working_copy(
    reg: ToolRegistry, state, ctx: ToolContext
) -> None:
    result = reg.execute("point_spacecraft", {"target_id": "T1"}, state, ctx)
    assert result.success
    assert result.state_changed is True
    assert result.state is not None
    assert result.state.attitude.pointing_target == "target:T1"
    assert result.state.payload.target_status == TargetStatus.VISIBLE
    assert result.state.attitude.valid is True
    # The authoritative state must be untouched.
    assert state.attitude.pointing_target == "nadir"
    assert state.payload.target_status == TargetStatus.UNKNOWN


def test_capture_requires_pointing(reg: ToolRegistry, state, ctx: ToolContext) -> None:
    result = reg.execute("capture_image", {"target_id": "T1"}, state, ctx)
    assert result.success is False
    assert result.output["captured"] is False
    assert result.error["code"] == "NOT_POINTED"


def test_point_then_capture_succeeds(reg: ToolRegistry, state, ctx: ToolContext) -> None:
    pointed = reg.execute("point_spacecraft", {"target_id": "T1"}, state, ctx)
    assert pointed.success and pointed.state is not None
    captured = reg.execute(
        "capture_image", {"target_id": "T1", "exposure_s": 1.0}, pointed.state, ctx
    )
    assert captured.success
    assert captured.output["captured"] is True
    assert captured.output["images_captured"] == 1
    assert captured.state_changed is True
    assert captured.state is not None
    assert captured.state.payload.images_captured == 1


# --------------------------------------------------------------------------- #
# Delegating READ tools (fail closed when not wired)
# --------------------------------------------------------------------------- #
def test_simulate_action_fails_closed_without_wiring(
    reg: ToolRegistry, state, ctx: ToolContext
) -> None:
    result = reg.execute(
        "simulate_action",
        {"action_tool": "point_spacecraft", "action_parameters": {"target_id": "T1"}},
        state,
        ctx,
    )
    assert result.success is False
    assert result.error["code"] == "SIMULATION_UNAVAILABLE"


def test_validate_action_fails_closed_without_wiring(
    reg: ToolRegistry, state, ctx: ToolContext
) -> None:
    result = reg.execute(
        "validate_action",
        {"action_tool": "point_spacecraft", "action_parameters": {"target_id": "T1"}},
        state,
        ctx,
    )
    assert result.success is False
    assert result.error["code"] == "VALIDATION_UNAVAILABLE"


def test_simulate_action_wired(app, reg: ToolRegistry, state) -> None:
    runtime = app.build_runtime(persist=False)
    result = reg.execute(
        "simulate_action",
        {
            "action_tool": "point_spacecraft",
            "action_parameters": {"target_id": "T1"},
            "horizon_s": 120.0,
            "step_s": 10.0,
        },
        state,
        runtime.ctx,
    )
    assert result.success
    assert result.output["status"] == "COMPLETED"
    assert result.output["synthetic"] is True


def test_validate_action_wired_has_no_system_escape_hatch(
    app, reg: ToolRegistry, state
) -> None:
    # The validate_action tool submits under the identity "system.dry_run",
    # which has no agent card -> the gate denies at the permission stage.
    runtime = app.build_runtime(persist=False)
    result = reg.execute(
        "validate_action",
        {"action_tool": "point_spacecraft", "action_parameters": {"target_id": "T1"}},
        state,
        runtime.ctx,
    )
    assert result.success is False
    assert result.output["decision"] == "REJECTED"
    assert result.output["rejected_stage"] == "permission"


# --------------------------------------------------------------------------- #
# Permission helpers
# --------------------------------------------------------------------------- #
def test_check_permissions_denies_disallowed_tool() -> None:
    with pytest.raises(PermissionDenied):
        ToolRegistry.check_permissions(
            agent_id="agent.orbit",
            allowed_tools=["get_spacecraft_state"],
            risk_ceiling=RiskClass.READ,
            tool_name="point_spacecraft",
        )


def test_risk_rank_ordering() -> None:
    assert ToolRegistry.risk_rank(RiskClass.READ) < ToolRegistry.risk_rank(
        RiskClass.STATE_CHANGING
    )
    assert ToolRegistry.risk_rank(RiskClass.STATE_CHANGING) < ToolRegistry.risk_rank(
        RiskClass.HIGH_RISK
    )


def test_risk_exceeds_ceiling() -> None:
    assert ToolRegistry.risk_exceeds_ceiling(RiskClass.STATE_CHANGING, RiskClass.READ) is True
    assert ToolRegistry.risk_exceeds_ceiling(RiskClass.READ, RiskClass.STATE_CHANGING) is False
    assert ToolRegistry.risk_exceeds_ceiling(RiskClass.STATE_CHANGING, RiskClass.STATE_CHANGING) is False
