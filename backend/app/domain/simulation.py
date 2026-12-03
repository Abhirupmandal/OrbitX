"""Simulation request/result models (docs/SIMULATION_INTERFACE.md §3)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import SimulationStatus


class SimulatedAction(BaseModel):
    """One action to be applied inside a simulation timeline."""

    model_config = ConfigDict(extra="forbid")

    index: int = 0
    tool_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    apply_at_s: float = Field(ge=0, default=0.0)


class FaultSpec(BaseModel):
    """A deterministic fault to model inside a simulation."""

    model_config = ConfigDict(extra="forbid")

    fault_type: str
    onset_s: float = Field(ge=0, default=0.0)
    severity: str = "HIGH"
    parameters: dict[str, Any] = Field(default_factory=dict)
    injected: bool = True


class ConstraintViolation(BaseModel):
    """A safety-relevant envelope breach observed in simulation."""

    model_config = ConfigDict(extra="forbid")

    constraint: str
    value: float
    limit: float
    at_s: float


class SimStatePoint(BaseModel):
    """A single time-ordered point of the predicted trajectory."""

    model_config = ConfigDict(extra="forbid")

    t_s: float
    battery_soc: float
    temperature_k: float
    mode: str


class SimulationRequest(BaseModel):
    """Input to :meth:`SimulationService.run_simulation`."""

    model_config = ConfigDict(extra="forbid")

    simulation_id: str
    mission_id: str | None = None
    action_id: str | None = None
    scenario_name: str | None = None
    initial_state: dict[str, Any] = Field(
        description="A serialized SpacecraftState snapshot; never mutated."
    )
    actions: list[SimulatedAction] = Field(default_factory=list)
    faults: list[FaultSpec] = Field(default_factory=list)
    horizon_s: float = Field(gt=0, default=120.0)
    step_s: float = Field(gt=0, default=10.0)
    physics_profile: str = "lightweight_v1"
    seed: int | None = None
    config_version: str = "phase1"


class SimulationResult(BaseModel):
    """Output of :meth:`SimulationService.run_simulation`."""

    model_config = ConfigDict(extra="forbid")

    simulation_id: str
    status: SimulationStatus
    predicted_states: list[SimStatePoint] = Field(default_factory=list)
    predicted_final_state: dict[str, Any] = Field(default_factory=dict)
    action_outcomes: list[dict[str, Any]] = Field(default_factory=list)
    constraint_violations: list[ConstraintViolation] = Field(default_factory=list)
    safety_metrics: dict[str, float] = Field(default_factory=dict)
    mission_success_prediction: bool | None = None
    synthetic: bool = True
    physics_profile: str = "lightweight_v1"
    seed: int | None = None
    config_version: str = "phase1"
    wall_time_ms: int = 0
    error: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status == SimulationStatus.COMPLETED
