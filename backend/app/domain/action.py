"""Action, gate, and execution-result models (docs/SAFETY.md §2, docs/DATA_MODEL.md §2.17–2.18)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import ActionStatus, GateDecision, GateStage, RiskClass


class ProposedAction(BaseModel):
    """The only vehicle by which an agent requests a state change.

    A :class:`ProposedAction` is *inert*: it becomes an ``Action`` only after the
    Execution Gate approves it.
    """

    model_config = ConfigDict(extra="forbid")

    action_id: str
    mission_id: str | None = None
    spacecraft_id: str
    requesting_agent: str = Field(description="Agent ID (or 'system') that proposed this.")
    tool_name: str = Field(description="Registered tool name to be invoked.")
    parameters: dict[str, Any] = Field(default_factory=dict)
    expected_effects: list[str] = Field(default_factory=list)
    risk_class: RiskClass = RiskClass.READ
    rationale: str = Field(default="", max_length=2000, description="Concise rationale for audit.")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    requires_human_approval: bool = False
    timestamp: str


class SafetyCheck(BaseModel):
    """Result of a single gate stage (docs/DATA_MODEL.md §2.23)."""

    model_config = ConfigDict(extra="forbid")

    stage: GateStage
    passed: bool
    reason: str = ""
    detail: dict[str, Any] = Field(default_factory=dict)


class GateResult(BaseModel):
    """Full record of an Execution Gate evaluation for one action."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    decision: GateDecision
    checks: list[SafetyCheck] = Field(default_factory=list)
    rejected_stage: GateStage | None = None
    rejected_reason: str | None = None
    simulation_id: str | None = None
    human_approval_required: bool = False
    human_approved: bool | None = None
    human_operator: str | None = None

    def check(self, stage: GateStage) -> SafetyCheck | None:
        for c in self.checks:
            if c.stage == stage:
                return c
        return None


class ExecutionResult(BaseModel):
    """Outcome of turning an approved proposal into an effect."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    accepted: bool
    simulated: bool = False
    verified: bool = False
    executed: bool = False
    status: ActionStatus
    failure_stage: GateStage | None = None
    failure_reason: str | None = None
    resulting_state_id: str | None = None
    event_ids: list[str] = Field(default_factory=list)
    output: dict[str, Any] = Field(default_factory=dict)
