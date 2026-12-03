"""The initial ORBIT-X tool catalog (Phase 1, eight tools).

| Tool                    | Risk class      | Effect                                  |
|-------------------------|-----------------|-----------------------------------------|
| ``get_spacecraft_state``| READ            | none (observes)                         |
| ``propagate_orbit``     | READ            | none (predicts)                         |
| ``check_target_visibility`` | READ        | none (observes)                         |
| ``calculate_power``     | READ            | none (predicts)                         |
| ``simulate_action``     | READ            | none (delegates to SimulationService)   |
| ``validate_action``     | READ            | none (delegates to the gate)            |
| ``point_spacecraft``    | STATE_CHANGING  | settles attitude on a target            |
| ``capture_image``       | STATE_CHANGING  | captures once pointing + visible        |

READ tools are side-effect free and safe to call anywhere. STATE_CHANGING tools
mutate only the *working copy* handed to them; the runtime keeps the
authoritative state untouched.
"""
from __future__ import annotations

from typing import Any

from app.domain.enums import PayloadMode, PowerMode, RiskClass, TargetStatus
from app.domain.spacecraft import SpacecraftState
from app.simulation import physics
from app.simulation.targets import seconds_until_window, visible_targets
from app.tools.contracts import (
    CalculatePowerParams,
    CaptureImageParams,
    CheckVisibilityParams,
    GetStateParams,
    PointSpacecraftParams,
    PropagateOrbitParams,
    SimulateActionParams,
    ToolContext,
    ToolResult,
    ToolSpec,
    ValidateActionParams,
)


def _state_summary(state: SpacecraftState) -> dict[str, Any]:
    return {
        "spacecraft_id": state.spacecraft_id,
        "sim_time_s": round(state.sim_time_s, 6),
        "mode": state.mode.value,
        "health": state.health.value,
        "battery_soc": round(state.power.battery_soc, 6),
        "eclipse": state.power.eclipse,
        "orbit_phase_rad": round(state.orbit.phase_rad, 6),
        "pointing_target": state.attitude.pointing_target,
        "payload_mode": state.payload.mode.value,
        "images_captured": state.payload.images_captured,
    }


# --- READ tools -------------------------------------------------------------
def _get_spacecraft_state(state: SpacecraftState, params: GetStateParams, ctx: ToolContext) -> ToolResult:
    return ToolResult(
        tool_name="get_spacecraft_state",
        output=_state_summary(state),
        state_changed=False,
    )


def _propagate_orbit(state: SpacecraftState, params: PropagateOrbitParams, ctx: ToolContext) -> ToolResult:
    """Predict the state ``duration_s`` ahead without mutating the input."""
    predicted = state.clone()
    steps = max(1, int(round(params.duration_s / 10.0)))
    dt = params.duration_s / steps
    for _ in range(steps):
        predicted = physics.step_state(predicted, dt_s=dt)
    return ToolResult(
        tool_name="propagate_orbit",
        output={
            "duration_s": params.duration_s,
            "predicted": _state_summary(predicted),
            "predicted_phase_rad": round(predicted.orbit.phase_rad, 6),
            "synthetic": True,
        },
        state_changed=False,
    )


def _check_target_visibility(
    state: SpacecraftState, params: CheckVisibilityParams, ctx: ToolContext
) -> ToolResult:
    target = ctx.targets.get(params.target_id)
    if target is None:
        return ToolResult(
            tool_name="check_target_visibility",
            success=False,
            output={"target_id": params.target_id, "visible": False, "known": False},
            error={"code": "UNKNOWN_TARGET", "message": f"unknown target '{params.target_id}'"},
        )

    phase = state.orbit.phase_rad
    at_s = params.at_time_s
    if at_s > 0:
        phase = physics.advance_phase(phase, at_s, state.orbit.period_s)

    visible = physics.target_visible(target.phase_rad, phase, target.half_window_rad)
    wait_s = 0.0 if visible else seconds_until_window(target, phase, state.orbit.period_s)
    return ToolResult(
        tool_name="check_target_visibility",
        output={
            "target_id": target.target_id,
            "visible": visible,
            "at_time_s": at_s,
            "spacecraft_phase_rad": round(phase, 6),
            "seconds_until_window": round(wait_s, 3),
            "currently_visible_targets": visible_targets(state.orbit.phase_rad),
            "synthetic": True,
        },
        state_changed=False,
    )


def _calculate_power(state: SpacecraftState, params: CalculatePowerParams, ctx: ToolContext) -> ToolResult:
    """Predict the power budget over ``duration_s`` under a candidate mode."""
    probe = state.clone()
    probe.mode = params.mode
    if params.mode.value == "SAFE":
        probe.power.power_mode = PowerMode.SAFE
    elif params.mode.value == "LOW_POWER":
        probe.power.power_mode = PowerMode.LOW_POWER

    steps = max(1, int(round(params.duration_s / 10.0)))
    dt = params.duration_s / steps
    min_soc = probe.power.battery_soc
    eclipse_seconds = 0.0
    for _ in range(steps):
        probe = physics.step_state(probe, dt_s=dt)
        min_soc = min(min_soc, probe.power.battery_soc)
        if probe.power.eclipse:
            eclipse_seconds += dt

    config = ctx.config
    operational_floor = getattr(config, "operational_battery_soc", 0.30)
    return ToolResult(
        tool_name="calculate_power",
        output={
            "duration_s": params.duration_s,
            "mode": params.mode.value,
            "predicted_final_soc": round(probe.power.battery_soc, 6),
            "predicted_min_soc": round(min_soc, 6),
            "eclipse_seconds": round(eclipse_seconds, 3),
            "meets_operational_floor": min_soc >= operational_floor,
            "operational_floor": operational_floor,
            "synthetic": True,
        },
        state_changed=False,
    )


def _simulate_action(state: SpacecraftState, params: SimulateActionParams, ctx: ToolContext) -> ToolResult:
    if ctx.run_simulation is None:
        return ToolResult(
            tool_name="simulate_action",
            success=False,
            error={"code": "SIMULATION_UNAVAILABLE", "message": "simulation service not wired"},
        )
    result = ctx.run_simulation(
        state,
        tool_name=params.action_tool,
        parameters=params.action_parameters,
        horizon_s=params.horizon_s,
        step_s=params.step_s,
    )
    return ToolResult(
        tool_name="simulate_action",
        success=bool(getattr(result, "ok", False)),
        output={
            "action_tool": params.action_tool,
            "simulation_id": getattr(result, "simulation_id", None),
            "status": getattr(getattr(result, "status", None), "value", None),
            "constraint_violations": [
                v.model_dump() for v in getattr(result, "constraint_violations", [])
            ],
            "mission_success_prediction": getattr(result, "mission_success_prediction", None),
            "synthetic": True,
        },
        state_changed=False,
    )


def _validate_action(state: SpacecraftState, params: ValidateActionParams, ctx: ToolContext) -> ToolResult:
    if ctx.validate_action is None:
        return ToolResult(
            tool_name="validate_action",
            success=False,
            error={"code": "VALIDATION_UNAVAILABLE", "message": "gate not wired"},
        )
    gate = ctx.validate_action(
        state,
        tool_name=params.action_tool,
        parameters=params.action_parameters,
    )
    checks = {c.stage.value: c.passed for c in getattr(gate, "checks", [])}
    return ToolResult(
        tool_name="validate_action",
        success=bool(checks) and all(checks.values()),
        output={
            "action_tool": params.action_tool,
            "decision": getattr(getattr(gate, "decision", None), "value", None),
            "checks": checks,
            "rejected_stage": getattr(getattr(gate, "rejected_stage", None), "value", None),
            "rejected_reason": getattr(gate, "rejected_reason", None),
        },
        state_changed=False,
    )


# --- STATE_CHANGING tools ---------------------------------------------------
def _point_spacecraft(state: SpacecraftState, params: PointSpacecraftParams, ctx: ToolContext) -> ToolResult:
    target = ctx.targets.get(params.target_id)
    if target is None:
        return ToolResult(
            tool_name="point_spacecraft",
            success=False,
            error={"code": "UNKNOWN_TARGET", "message": f"unknown target '{params.target_id}'"},
        )

    working = state.clone()
    working.attitude.q = physics.pointing_quaternion(target.phase_rad)
    working.attitude.omega_rad_s = (0.0, 0.0, 0.0)
    working.attitude.pointing_target = f"target:{target.target_id}"
    working.attitude.valid = True
    working.payload.target_id = target.target_id
    visible = physics.target_visible(
        target.phase_rad, working.orbit.phase_rad, target.half_window_rad
    )
    working.payload.target_status = TargetStatus.VISIBLE if visible else TargetStatus.NOT_VISIBLE
    if working.payload.mode != PayloadMode.FAULT:
        working.payload.mode = PayloadMode.READY

    return ToolResult(
        tool_name="point_spacecraft",
        output={
            "target_id": target.target_id,
            "pointing_target": working.attitude.pointing_target,
            "target_status": working.payload.target_status.value,
            "settle_time_s": 15.0,
        },
        state_changed=True,
        state=working,
    )


def _capture_image(state: SpacecraftState, params: CaptureImageParams, ctx: ToolContext) -> ToolResult:
    target = ctx.targets.get(params.target_id)
    if target is None:
        return ToolResult(
            tool_name="capture_image",
            success=False,
            error={"code": "UNKNOWN_TARGET", "message": f"unknown target '{params.target_id}'"},
        )

    working = state.clone()
    if not working.payload.imaging_capable or working.payload.mode == PayloadMode.FAULT:
        return ToolResult(
            tool_name="capture_image",
            success=False,
            output={"target_id": target.target_id, "captured": False},
            error={"code": "PAYLOAD_UNAVAILABLE", "message": "payload is not imaging-capable"},
        )

    pointed = working.attitude.pointing_target == f"target:{target.target_id}"
    visible = physics.target_visible(
        target.phase_rad, working.orbit.phase_rad, target.half_window_rad
    )
    if not pointed:
        return ToolResult(
            tool_name="capture_image",
            success=False,
            output={"target_id": target.target_id, "captured": False, "reason": "NOT_POINTED"},
            error={"code": "NOT_POINTED", "message": "spacecraft is not pointed at the target"},
        )
    if not visible:
        return ToolResult(
            tool_name="capture_image",
            success=False,
            output={"target_id": target.target_id, "captured": False, "reason": "NOT_VISIBLE"},
            error={"code": "TARGET_NOT_VISIBLE", "message": "target is outside its visibility window"},
        )

    working.payload.mode = PayloadMode.IMAGING
    working.payload.images_captured = working.payload.images_captured + 1
    working.payload.target_status = TargetStatus.VISIBLE
    return ToolResult(
        tool_name="capture_image",
        output={
            "target_id": target.target_id,
            "captured": True,
            "exposure_s": params.exposure_s,
            "images_captured": working.payload.images_captured,
        },
        state_changed=True,
        state=working,
    )


# --- Registration -----------------------------------------------------------
def build_catalog() -> list[ToolSpec]:
    """Return the immutable Phase 1 tool catalog."""

    def spec(
        name: str,
        description: str,
        risk: RiskClass,
        model: type,
        handler,
        read_only: bool = False,
    ) -> ToolSpec:
        return ToolSpec(
            name=name,
            description=description,
            risk_class=risk,
            parameters_model=model,
            handler=handler,
            read_only=read_only,
        )

    return [
        spec(
            "get_spacecraft_state",
            "Read the current authoritative spacecraft state summary.",
            RiskClass.READ,
            GetStateParams,
            _get_spacecraft_state,
            read_only=True,
        ),
        spec(
            "propagate_orbit",
            "Deterministically predict the spacecraft state a duration ahead.",
            RiskClass.READ,
            PropagateOrbitParams,
            _propagate_orbit,
            read_only=True,
        ),
        spec(
            "check_target_visibility",
            "Check whether a target is inside its visibility window now or at an offset.",
            RiskClass.READ,
            CheckVisibilityParams,
            _check_target_visibility,
            read_only=True,
        ),
        spec(
            "calculate_power",
            "Predict the power budget over a duration under a candidate mode.",
            RiskClass.READ,
            CalculatePowerParams,
            _calculate_power,
            read_only=True,
        ),
        spec(
            "simulate_action",
            "Run the lightweight simulator against a candidate action.",
            RiskClass.READ,
            SimulateActionParams,
            _simulate_action,
            read_only=True,
        ),
        spec(
            "validate_action",
            "Dry-run a candidate action through the Execution Gate (no execution).",
            RiskClass.READ,
            ValidateActionParams,
            _validate_action,
            read_only=True,
        ),
        spec(
            "point_spacecraft",
            "Slew the spacecraft to point at a named target.",
            RiskClass.STATE_CHANGING,
            PointSpacecraftParams,
            _point_spacecraft,
        ),
        spec(
            "capture_image",
            "Capture an image of a target that is pointed at and visible.",
            RiskClass.STATE_CHANGING,
            CaptureImageParams,
            _capture_image,
        ),
    ]
