"""Tool runtime contracts: parameter models, results, and the tool spec type.

Every tool declares:

* a stable ``name`` (the only identifier agents may use),
* a ``risk_class`` (READ / STATE_CHANGING / HIGH_RISK),
* a typed Pydantic ``parameters_model`` (schema validation is the tool's own
  first line of defence and is re-checked by the Execution Gate), and
* a pure ``handler`` that receives a *working copy* of the spacecraft state plus
  resolved parameters and returns a :class:`ToolResult`.

Handlers never touch the authoritative state, never write events, and never
call another tool (except the two explicitly-delegated introspection tools,
which go through :class:`ToolContext`). This keeps execution deterministic and
trivially testable.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import OperatingMode, RiskClass
from app.domain.spacecraft import SpacecraftState
from app.simulation.targets import Target


# --- Parameter models -------------------------------------------------------
class GetStateParams(BaseModel):
    """No parameters: reading the current state needs no input."""

    model_config = ConfigDict(extra="forbid")


class PropagateOrbitParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_s: float = Field(gt=0, le=86400.0, description="Propagation interval, seconds.")


class CheckVisibilityParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str = Field(min_length=1, max_length=64)
    at_time_s: float = Field(ge=0, le=86400.0, default=0.0, description="Offset from now, seconds.")


class CalculatePowerParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duration_s: float = Field(gt=0, le=86400.0)
    mode: OperatingMode = OperatingMode.NOMINAL


class PointSpacecraftParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str = Field(min_length=1, max_length=64)


class CaptureImageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str = Field(min_length=1, max_length=64)
    exposure_s: float = Field(gt=0, le=60.0, default=1.0)


class SimulateActionParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_tool: str = Field(min_length=1, max_length=48)
    action_parameters: dict[str, Any] = Field(default_factory=dict)
    horizon_s: float = Field(gt=0, le=86400.0, default=120.0)
    step_s: float = Field(gt=0, le=3600.0, default=10.0)


class ValidateActionParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_tool: str = Field(min_length=1, max_length=48)
    action_parameters: dict[str, Any] = Field(default_factory=dict)


# --- Results ----------------------------------------------------------------
class ToolResult(BaseModel):
    """Structured tool output. ``state`` is the (possibly updated) working copy."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str
    success: bool = True
    output: dict[str, Any] = Field(default_factory=dict)
    state_changed: bool = False
    error: dict[str, Any] | None = None
    #: The working state after the tool ran. Populated by the runtime, not the
    #: handler, so handlers cannot accidentally leak or mutate shared state.
    state: SpacecraftState | None = None


# --- Context ----------------------------------------------------------------
@dataclass
class ToolContext:
    """Dependencies a tool may consult.

    ``run_simulation`` and ``validate_action`` are injected by the application
    layer to avoid an import cycle between tools, the simulator, and the gate.
    When they are ``None`` the corresponding introspection tool fails *closed*
    with a structured error rather than silently succeeding.
    """

    targets: Mapping[str, Target]
    run_simulation: Callable[..., Any] | None = None
    validate_action: Callable[..., Any] | None = None
    config: Any = None
    extras: dict[str, Any] = field(default_factory=dict)


# --- Spec -------------------------------------------------------------------
ToolHandler = Callable[[SpacecraftState, BaseModel, ToolContext], ToolResult]


@dataclass(frozen=True)
class ToolSpec:
    """Immutable description of a registered tool."""

    name: str
    description: str
    risk_class: RiskClass
    parameters_model: type[BaseModel]
    handler: ToolHandler
    #: True for tools that never change the working state.
    read_only: bool = False
