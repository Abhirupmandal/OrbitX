"""Mission models (docs/DATA_MODEL.md §2.10–2.12)."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import MissionPhase, MissionStatus, MissionType, Priority


class MissionConstraints(BaseModel):
    """Mission-level constraints used by the planner, simulator, and gate."""

    model_config = ConfigDict(extra="forbid")

    max_duration_s: float = Field(gt=0, default=3600.0)
    min_battery_soc: float = Field(ge=0.0, le=1.0, default=0.30)
    require_target_visibility: bool = True
    max_actions: int = Field(gt=0, default=16)


class MissionGoal(BaseModel):
    """Typed mission goal (docs/DATA_MODEL.md §2.11)."""

    model_config = ConfigDict(extra="forbid")

    objective: str
    target_id: str | None = None
    success_criteria: list[str] = Field(default_factory=list)


class Mission(BaseModel):
    """A mission definition and its lifecycle state."""

    model_config = ConfigDict(extra="forbid")

    mission_id: str
    mission_type: MissionType = MissionType.OBSERVE_TARGET
    goal: MissionGoal
    constraints: MissionConstraints = Field(default_factory=MissionConstraints)
    spacecraft_id: str
    status: MissionStatus = MissionStatus.CREATED
    phase: MissionPhase = MissionPhase.INIT
    priority: Priority = Priority.NORMAL
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
