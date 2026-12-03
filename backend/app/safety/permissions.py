"""Permission helpers for the Execution Gate.

Permissions are a property of the *agent*, derived from its ``AgentCard``:
an explicit tool allow-list and a risk ceiling. There is no global "system"
escape hatch: an action with no resolvable agent card is denied.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.agent import AgentCard
from app.domain.enums import RiskClass
from app.tools.registry import ToolRegistry


@dataclass(frozen=True)
class PermissionOutcome:
    """Result of a permission evaluation."""

    passed: bool
    reason: str = ""
    detail: dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.detail is None:
            object.__setattr__(self, "detail", {})


def evaluate_permission(
    *,
    agent_card: AgentCard | None,
    tool_name: str,
    risk_class: RiskClass,
) -> PermissionOutcome:
    """Return whether ``agent_card`` may invoke ``tool_name`` at ``risk_class``."""
    if agent_card is None:
        return PermissionOutcome(
            passed=False,
            reason="no agent identity supplied; actions require an explicit agent",
            detail={"tool_name": tool_name},
        )

    if tool_name not in agent_card.allowed_tools:
        return PermissionOutcome(
            passed=False,
            reason=f"tool '{tool_name}' is not in the agent's allow-list",
            detail={
                "agent_id": agent_card.agent_id,
                "tool_name": tool_name,
                "allowed_tools": list(agent_card.allowed_tools),
            },
        )

    if ToolRegistry.risk_exceeds_ceiling(risk_class, agent_card.risk_ceiling):
        return PermissionOutcome(
            passed=False,
            reason=(
                f"risk class {risk_class.value} exceeds agent ceiling "
                f"{agent_card.risk_ceiling.value}"
            ),
            detail={
                "agent_id": agent_card.agent_id,
                "risk_class": risk_class.value,
                "risk_ceiling": agent_card.risk_ceiling.value,
            },
        )

    return PermissionOutcome(passed=True, reason="permitted", detail={"agent_id": agent_card.agent_id})
