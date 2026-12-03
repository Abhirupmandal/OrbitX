"""Deterministic lightweight simulation engine.

``predict`` is a pure function: given the same :class:`SimulationRequest`, the
same initial state, and the same action applier, it returns exactly the same
:class:`SimulationResult`. There is no wall-clock dependence, no randomness, and
no I/O. The initial state is deep-copied before any mutation, so the caller's
authoritative state can never be altered through this path.

Ordering within each timestep is fixed and documented:
1. apply faults whose ``onset_s`` has been reached,
2. apply actions whose ``apply_at_s`` has been reached,
3. integrate the state forward by ``dt``,
4. evaluate constraints.

This ordering guarantees that a fault injected at ``t`` affects the same step as
an action planned for ``t``.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from app.domain.enums import (
    LinkStatus,
    OperatingMode,
    PayloadMode,
    PowerMode,
    SimulationStatus,
    TargetStatus,
)
from app.domain.simulation import (
    ConstraintViolation,
    FaultSpec,
    SimStatePoint,
    SimulationRequest,
    SimulationResult,
)
from app.domain.spacecraft import SpacecraftState
from app.simulation import physics
from app.simulation.physics import DynamicsProfile

#: An action applier maps (working_state, tool_name, parameters) to a structured
#: outcome dict and a new working state. It must never mutate the input state.
ActionApplier = Callable[[SpacecraftState, str, dict[str, Any]], tuple[SpacecraftState, dict[str, Any]]]


def _identity_applier(state: SpacecraftState, tool_name: str, parameters: dict[str, Any]):
    return state, {"applied": False, "reason": "NO_APPLIER"}


def _point(t_s: float, state: SpacecraftState) -> SimStatePoint:
    return SimStatePoint(
        t_s=round(t_s, 6),
        battery_soc=round(state.power.battery_soc, 6),
        temperature_k=round(state.thermal.temperature_k, 6),
        mode=state.mode.value,
    )


def _apply_fault(state: SpacecraftState, fault: FaultSpec) -> tuple[SpacecraftState, dict[str, Any]]:
    """Apply one deterministic fault to a working state."""
    note: dict[str, Any] = {"applied": False}
    if not fault.injected:
        note["reason"] = "NOT_INJECTED"
        return state, note

    ftype = fault.fault_type
    if ftype == "LOW_BATTERY":
        soc = float(fault.parameters.get("soc", 0.10))
        soc = min(max(soc, 0.0), 1.0)
        energy = soc * state.power.battery_capacity_wh
        state.power = state.power.model_copy(
            update={"battery_soc": soc, "battery_energy_wh": energy}
        )
        state.mode = OperatingMode.LOW_POWER
        state.power.power_mode = PowerMode.LOW_POWER
        note.update(applied=True, soc=soc)
    elif ftype == "THERMAL_OVERHEAT":
        factor = float(fault.parameters.get("factor", 1.1))
        state.thermal = state.thermal.model_copy(
            update={"temperature_k": state.thermal.limit_k * factor}
        )
        note.update(applied=True, temperature_k=state.thermal.temperature_k)
    elif ftype == "POWER_GENERATION_DROP":
        factor = float(fault.parameters.get("factor", 0.5))
        state.power = state.power.model_copy(
            update={"nominal_generation_w": state.power.nominal_generation_w * factor}
        )
        note.update(applied=True, factor=factor)
    elif ftype == "COMMUNICATION_LOSS":
        state.comms = state.comms.model_copy(
            update={"link_status": LinkStatus.DOWN, "packet_loss": 1.0, "bandwidth_bps": 0.0}
        )
        note.update(applied=True)
    elif ftype in ("SENSOR_FAILURE", "ATTITUDE_DEGRADATION"):
        state.attitude = state.attitude.model_copy(update={"valid": False})
        note.update(applied=True)
    elif ftype == "ACTUATOR_FAILURE":
        state.payload = state.payload.model_copy(
            update={"mode": PayloadMode.FAULT, "imaging_capable": False}
        )
        note.update(applied=True)
    else:
        note.update(applied=True, reason="UNMODELLED_FAULT")
    return state, note


def evaluate_constraints(
    state: SpacecraftState,
    at_s: float,
    *,
    emergency_battery_soc: float,
    operational_battery_soc: float,
) -> list[ConstraintViolation]:
    """Return constraint violations present in ``state`` at time ``at_s``."""
    violations: list[ConstraintViolation] = []
    soc = state.power.battery_soc
    if soc < emergency_battery_soc:
        violations.append(
            ConstraintViolation(
                constraint="battery_soc_emergency", value=soc, limit=emergency_battery_soc, at_s=at_s
            )
        )
    elif soc < operational_battery_soc:
        violations.append(
            ConstraintViolation(
                constraint="battery_soc_operational", value=soc, limit=operational_battery_soc, at_s=at_s
            )
        )
    if state.thermal.temperature_k > state.thermal.limit_k:
        violations.append(
            ConstraintViolation(
                constraint="thermal_limit",
                value=state.thermal.temperature_k,
                limit=state.thermal.limit_k,
                at_s=at_s,
            )
        )
    return violations


def predict(
    request: SimulationRequest,
    *,
    apply_action: ActionApplier | None = None,
    profile: DynamicsProfile = physics.DEFAULT_PROFILE,
    emergency_battery_soc: float = 0.15,
    operational_battery_soc: float = 0.30,
    success_predicate: Callable[[SpacecraftState], bool] | None = None,
) -> SimulationResult:
    """Run a deterministic forward prediction for ``request``.

    Never raises for modelled failure modes; unexpected exceptions are captured
    and returned as a ``FAILED`` result so the caller can fail closed.
    """
    started = time.monotonic()
    applier = apply_action or _identity_applier

    try:
        initial = SpacecraftState.model_validate(request.initial_state)
    except Exception as exc:  # noqa: BLE001 - malformed input fails closed
        return SimulationResult(
            simulation_id=request.simulation_id,
            status=SimulationStatus.FAILED,
            physics_profile=profile.name,
            seed=request.seed,
            config_version=request.config_version,
            wall_time_ms=int((time.monotonic() - started) * 1000),
            error={"code": "INVALID_INITIAL_STATE", "message": str(exc)},
        )

    state = initial.clone()
    horizon = request.horizon_s
    step = min(request.step_s, horizon)

    actions = sorted(request.actions, key=lambda a: (a.apply_at_s, a.index))
    faults = sorted(request.faults, key=lambda f: (f.onset_s, f.fault_type))

    applied_actions: set[int] = set()
    applied_faults: set[int] = set()
    outcomes: list[dict[str, Any]] = []
    violations: list[ConstraintViolation] = []
    points: list[SimStatePoint] = [_point(0.0, state)]

    try:
        t = 0.0
        epsilon = 1e-9
        while t < horizon - epsilon:
            dt = min(step, horizon - t)

            for index, fault in enumerate(faults):
                if index in applied_faults or fault.onset_s > t + epsilon:
                    continue
                state, note = _apply_fault(state, fault)
                applied_faults.add(index)
                outcomes.append(
                    {"kind": "fault", "fault_type": fault.fault_type, "at_s": round(t, 6), **note}
                )

            for index, action in enumerate(actions):
                if index in applied_actions or action.apply_at_s > t + epsilon:
                    continue
                state, outcome = applier(state, action.tool_name, action.parameters)
                applied_actions.add(index)
                outcomes.append(
                    {
                        "kind": "action",
                        "tool_name": action.tool_name,
                        "index": action.index,
                        "at_s": round(t, 6),
                        **outcome,
                    }
                )

            state = physics.step_state(state, dt_s=dt, profile=profile)
            t += dt
            points.append(_point(t, state))
            violations.extend(
                evaluate_constraints(
                    state,
                    round(t, 6),
                    emergency_battery_soc=emergency_battery_soc,
                    operational_battery_soc=operational_battery_soc,
                )
            )

        min_soc = min((p.battery_soc for p in points), default=state.power.battery_soc)
        max_temp = max((p.temperature_k for p in points), default=state.thermal.temperature_k)
        final_state = state
        success = bool(success_predicate(final_state)) if success_predicate else None

        return SimulationResult(
            simulation_id=request.simulation_id,
            status=SimulationStatus.COMPLETED,
            predicted_states=points,
            predicted_final_state=final_state.model_dump(mode="json"),
            action_outcomes=outcomes,
            constraint_violations=violations,
            safety_metrics={
                "min_battery_soc": round(min_soc, 6),
                "max_temperature_k": round(max_temp, 6),
                "violation_count": float(len(violations)),
            },
            mission_success_prediction=success,
            synthetic=True,
            physics_profile=profile.name,
            seed=request.seed,
            config_version=request.config_version,
            wall_time_ms=int((time.monotonic() - started) * 1000),
        )
    except Exception as exc:  # noqa: BLE001 - never leak; report as FAILED
        return SimulationResult(
            simulation_id=request.simulation_id,
            status=SimulationStatus.FAILED,
            synthetic=True,
            physics_profile=profile.name,
            seed=request.seed,
            config_version=request.config_version,
            wall_time_ms=int((time.monotonic() - started) * 1000),
            error={"code": "SIMULATION_ERROR", "message": str(exc)},
        )


def detect_safe_mode(state: SpacecraftState, *, emergency_battery_soc: float) -> bool:
    """Return whether ``state`` must be forced into deterministic safe mode."""
    return (
        state.power.battery_soc < emergency_battery_soc
        or state.thermal.temperature_k > state.thermal.limit_k
        or state.attitude.valid is False
    )


def enter_safe_mode(state: SpacecraftState) -> SpacecraftState:
    """Return a copy of ``state`` placed in the deterministic safe-mode posture."""
    safe = state.clone()
    safe.mode = OperatingMode.SAFE
    safe.power.power_mode = PowerMode.SAFE
    if safe.payload.mode != PayloadMode.FAULT:
        safe.payload.mode = PayloadMode.STANDBY
    safe.payload.target_status = TargetStatus.UNKNOWN
    return safe
