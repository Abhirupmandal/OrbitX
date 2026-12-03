"""Simulation service: the sole gateway to the lightweight simulator.

``SimulationService.run_simulation`` is the contract named in the Phase 1
specification and in ``docs/SIMULATION_INTERFACE.md`` §4. It

* deep-copies the authoritative state before predicting (isolation invariant),
* applies candidate actions through the *same* tool registry used in execution,
  so "simulated" and "executed" cannot diverge for a supported action,
* records the run durably when a session is supplied, and
* emits ``SIMULATION_*`` events.

The service never mutates the authoritative state and never executes anything.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.domain.enums import EventSeverity, EventSubsystem, EventType, SimulationStatus
from app.domain.simulation import (
    FaultSpec,
    SimulatedAction,
    SimulationRequest,
    SimulationResult,
)
from app.domain.spacecraft import SpacecraftState
from app.platform import orm
from app.platform.config import Settings, get_settings
from app.platform.events import EventBus, utc_now_iso
from app.platform.ids import new_ulid
from app.simulation import engine, physics
from app.simulation.physics import DynamicsProfile
from app.simulation.targets import TARGETS
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry

SuccessPredicate = Callable[[SpacecraftState, SpacecraftState], bool]


@dataclass
class SimulationService:
    """Deterministic simulation gateway."""

    registry: ToolRegistry
    session: Session | None = None
    bus: EventBus | None = None
    settings: Settings = field(default_factory=get_settings)
    profile: DynamicsProfile = physics.DEFAULT_PROFILE
    #: Default success predicate ``(initial, final) -> bool``.
    success_predicate: SuccessPredicate | None = None

    # --- public API ---
    def run_simulation(
        self,
        initial_state: SpacecraftState,
        *,
        tool_name: str | None = None,
        parameters: dict[str, Any] | None = None,
        actions: list[SimulatedAction] | None = None,
        faults: list[FaultSpec] | None = None,
        horizon_s: float | None = None,
        step_s: float | None = None,
        mission_id: str | None = None,
        action_id: str | None = None,
        scenario_name: str | None = None,
        seed: int | None = None,
        simulation_id: str | None = None,
        success_predicate: SuccessPredicate | None = None,
    ) -> SimulationResult:
        """Run one deterministic prediction. Never mutates ``initial_state``."""
        if actions is None:
            actions = []
            if tool_name is not None:
                actions = [
                    SimulatedAction(index=0, tool_name=tool_name, parameters=dict(parameters or {}), apply_at_s=0.0)
                ]

        request = SimulationRequest(
            simulation_id=simulation_id or new_ulid(),
            mission_id=mission_id,
            action_id=action_id,
            scenario_name=scenario_name,
            initial_state=initial_state.model_dump(mode="json"),
            actions=actions,
            faults=faults or [],
            horizon_s=horizon_s or self.settings.sim_default_horizon_s,
            step_s=step_s or self.settings.sim_default_step_s,
            physics_profile=self.profile.name,
            seed=seed,
        )

        if self.bus is not None:
            self.bus.emit(
                EventType.SIMULATION_STARTED,
                subsystem=EventSubsystem.SIMULATION,
                component="simulation_service",
                mission_id=mission_id,
                payload={
                    "simulation_id": request.simulation_id,
                    "horizon_s": request.horizon_s,
                    "step_s": request.step_s,
                    "action_count": len(actions),
                    "fault_count": len(request.faults),
                    "synthetic": True,
                },
            )

        predicate = success_predicate or self._default_success
        result = engine.predict(
            request,
            apply_action=self._applier(),
            profile=self.profile,
            emergency_battery_soc=self.settings.emergency_battery_soc,
            operational_battery_soc=self.settings.operational_battery_soc,
            success_predicate=lambda final: predicate(initial_state, final),
        )

        self._record(result, mission_id=mission_id, action_id=action_id)
        self._emit_result(result, mission_id=mission_id)
        return result

    def simulate_action(
        self,
        initial_state: SpacecraftState,
        *,
        tool_name: str,
        parameters: dict[str, Any],
        mission_id: str | None = None,
        action_id: str | None = None,
        horizon_s: float | None = None,
        step_s: float | None = None,
        success_predicate: SuccessPredicate | None = None,
    ) -> SimulationResult:
        """Convenience wrapper used by the Execution Gate."""
        return self.run_simulation(
            initial_state,
            tool_name=tool_name,
            parameters=parameters,
            mission_id=mission_id,
            action_id=action_id,
            horizon_s=horizon_s,
            step_s=step_s,
            success_predicate=success_predicate,
        )

    # --- internals ---
    def _applier(self):
        ctx = ToolContext(targets=TARGETS)

        def apply(state: SpacecraftState, tool_name: str, params: dict[str, Any]):
            if not self.registry.has(tool_name):
                return state, {"applied": False, "reason": "UNKNOWN_TOOL", "tool_name": tool_name}
            result = self.registry.execute(tool_name, params, state, ctx)
            outcome: dict[str, Any] = {
                "applied": result.success,
                "state_changed": result.state_changed,
                "output": result.output,
            }
            if result.error:
                outcome["error"] = result.error
            return (result.state if result.state is not None else state), outcome

        return apply

    def _default_success(self, initial: SpacecraftState, final: SpacecraftState) -> bool:
        if self.success_predicate is not None:
            return self.success_predicate(initial, final)
        if final.mode.value == "FAULT":
            return False
        if final.power.battery_soc < self.settings.emergency_battery_soc:
            return False
        if final.thermal.temperature_k > final.thermal.limit_k:
            return False
        # Success = the mission produced new imaging or remained healthy.
        if final.payload.images_captured > initial.payload.images_captured:
            return True
        return final.mode.value in ("NOMINAL", "IMAGING") and final.health.value != "CRITICAL"

    def _record(self, result: SimulationResult, *, mission_id: str | None, action_id: str | None) -> None:
        if self.session is None:
            return
        self.session.add(
            orm.SimulationRow(
                simulation_id=result.simulation_id,
                mission_id=mission_id,
                action_id=action_id,
                status=result.status.value,
                seed=result.seed,
                payload=result.model_dump(mode="json"),
                created_at=utc_now_iso(),
            )
        )

    def _emit_result(self, result: SimulationResult, *, mission_id: str | None) -> None:
        if self.bus is None:
            return
        if result.status == SimulationStatus.COMPLETED:
            event_type = EventType.SIMULATION_COMPLETED
            severity = EventSeverity.INFO
        else:
            event_type = EventType.SIMULATION_FAILED
            severity = EventSeverity.ERROR
        self.bus.emit(
            event_type,
            subsystem=EventSubsystem.SIMULATION,
            component="simulation_service",
            mission_id=mission_id,
            severity=severity,
            payload={
                "simulation_id": result.simulation_id,
                "status": result.status.value,
                "mission_success_prediction": result.mission_success_prediction,
                "violation_count": len(result.constraint_violations),
                "safety_metrics": result.safety_metrics,
                "wall_time_ms": result.wall_time_ms,
                "synthetic": True,
            },
        )
