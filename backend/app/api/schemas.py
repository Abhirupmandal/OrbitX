"""Pydantic schemas for the HTTP API layer.

These models are deliberately *thin*: they re-expose the canonical domain
records (ProposedAction, SimulationResult, ExperimentRun, ...) with minimal
wrapping, so the OpenAPI contract stays close to the backend's typed contract.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import RiskClass


# --------------------------------------------------------------------------- #
# Health / meta
# --------------------------------------------------------------------------- #
class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    version: str
    uptime: str


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
class ToolDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    risk_class: RiskClass
    read_only: bool
    parameters: dict[str, Any] = Field(default_factory=dict, description="JSON Schema for the parameters.")


# --------------------------------------------------------------------------- #
# Agents
# --------------------------------------------------------------------------- #
class AgentDescriptor(BaseModel):
    """Public view of an agent card.

    Enum values are serialized exactly as the canonical domain enums define
    them (``AgentStatus`` / ``AgentHealth`` are UPPERCASE), so the API contract
    stays consistent with every other enum on the wire.
    """

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    role: str
    capabilities: list[str]
    allowed_tools: list[str]
    risk_ceiling: RiskClass
    model_configuration: dict[str, Any] = Field(default_factory=dict)
    status: str = "INACTIVE"
    health: str = "HEALTHY"


# --------------------------------------------------------------------------- #
# Events (append-only audit trail)
# --------------------------------------------------------------------------- #
class EventDescriptor(BaseModel):
    """The authoritative event envelope (docs/EVENT_MODEL.md §2).

    Mirrors ``orm.EventRow`` / ``domain.Event`` so the API preserves the full
    event envelope (type, provenance, correlation ids, payload) instead of
    collapsing it into a bare payload dict.
    """

    model_config = ConfigDict(extra="forbid")

    event_id: str
    trace_id: str
    sequence: int
    type: str
    source_subsystem: str
    source_component: str
    mission_id: str | None = None
    severity: str = "INFO"
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: str


# --------------------------------------------------------------------------- #
# Simulation
# --------------------------------------------------------------------------- #
class SimulateRequest(BaseModel):
    """A request to run the deterministic simulator (read-only, no execution)."""

    model_config = ConfigDict(extra="forbid")

    state: dict[str, Any]
    tool_name: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    horizon_s: float | None = Field(default=None, gt=0.0)
    step_s: float | None = Field(default=None, gt=0.0)
    mission_id: str | None = None
    seed: int | None = None


class ValidateActionRequest(BaseModel):
    """Dry-run an action through the Execution Gate without executing it."""

    model_config = ConfigDict(extra="forbid")

    state: dict[str, Any]
    tool_name: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    mission_id: str | None = None
    requesting_agent: str = Field(
        default="agent.mission",
        description="Agent id whose permissions the dry-run is evaluated against.",
    )
    rationale: str = Field(default="", max_length=2000)


# --------------------------------------------------------------------------- #
# Scenarios / experiments
# --------------------------------------------------------------------------- #
class RunScenarioRequest(BaseModel):
    """Run one named deterministic scenario (optionally persisted)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    persist: bool = False
    overrides: dict[str, Any] = Field(default_factory=dict)


class ScenarioSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    mission_type: str
    objective: str
    target_id: str | None = None
    seed: int | None = None
    human_approval_enabled: bool = False


# --------------------------------------------------------------------------- #
# Digital Twin (Phase 2 §11)
# --------------------------------------------------------------------------- #
class TelemetryPacket(BaseModel):
    """One telemetry packet (schema-validated before ingestion)."""

    model_config = ConfigDict(extra="forbid")

    measurements: dict[str, float]
    timestamp: str = Field(description="ISO-8601 UTC timestamp of the sample.")
    sequence: int = 0


class SnapshotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: str = Field(description="ISO-8601 UTC timestamp for the snapshot.")


class TwinSummary(BaseModel):
    """A concise, authoritative view of the current twin state."""

    model_config = ConfigDict(extra="forbid")

    spacecraft_id: str
    version: int
    mode: str
    sim_time_s: float
    timestamp: str
    last_telemetry_id: str | None = None
    telemetry_quality: str | None = None
    overall_health: str
    active_faults: int
    deviation_count: int
    snapshot_count: int


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_s: float = Field(gt=0, description="Simulation time (seconds) to replay to.")
