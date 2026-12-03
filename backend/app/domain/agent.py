"""Agent contract models (docs/AGENT_CONTRACT.md).

Phase 1 agents are deterministic. Regardless of implementation, every agent
advertises a typed :class:`AgentCard` and returns a structured
:class:`AgentResult`, and can only *propose* actions.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.action import ProposedAction
from app.domain.enums import AgentHealth, AgentStatus, ResultStatus, RiskClass, TaskKind


class AgentCard(BaseModel):
    """Machine-readable agent identity and capability declaration."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    name: str
    role: str
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    risk_ceiling: RiskClass = RiskClass.READ
    memory_read_scopes: list[str] = Field(default_factory=list)
    memory_write_scopes: list[str] = Field(default_factory=list)
    model_configuration: dict[str, Any] = Field(
        default_factory=lambda: {"kind": "deterministic", "model": "none"}
    )
    status: AgentStatus = AgentStatus.INACTIVE
    health: AgentHealth = AgentHealth.HEALTHY


class AgentTask(BaseModel):
    """A unit of work assigned to an agent."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    mission_id: str | None = None
    agent_id: str
    kind: TaskKind = TaskKind.TASK
    goal: str
    context: dict[str, Any] = Field(default_factory=dict)
    requires: list[str] = Field(default_factory=list)
    created_at: str


class AgentResult(BaseModel):
    """Structured agent output. Never carries unrestricted chain-of-thought."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    task_id: str
    agent_id: str
    status: ResultStatus
    recommendation: str = ""
    proposed_actions: list[ProposedAction] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    error: dict[str, Any] | None = None
