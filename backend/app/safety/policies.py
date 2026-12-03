"""Deterministic safety policies for the initial Phase 1 spacecraft.

A policy is a pure predicate over a :class:`PolicyContext`. Policies never call
tools, never mutate state, and never consult randomness or the clock. The gate
requires *every* applicable policy to pass; a policy that raises is treated as a
failure (fail closed).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.domain.action import ProposedAction
from app.domain.agent import AgentCard
from app.domain.enums import OperatingMode, PayloadMode, RiskClass, TargetStatus
from app.domain.mission import Mission
from app.domain.simulation import SimulationResult
from app.domain.spacecraft import SpacecraftState
from app.platform.config import Settings, get_settings
from app.simulation import physics
from app.simulation.targets import TARGETS, Target


@dataclass
class PolicyContext:
    """Everything a policy may consult. Contains no mutable shared state."""

    proposal: ProposedAction
    state: SpacecraftState
    mission: Mission | None = None
    agent_card: AgentCard | None = None
    simulation: SimulationResult | None = None
    actions_so_far: int = 0
    settings: Settings = field(default_factory=get_settings)
    targets: dict[str, Target] = field(default_factory=lambda: dict(TARGETS))


@dataclass(frozen=True)
class PolicyResult:
    """Outcome of a single policy evaluation."""

    policy: str
    passed: bool
    reason: str = ""
    detail: dict[str, Any] = field(default_factory=dict)


class SafetyPolicy(Protocol):
    """Structural type for a deterministic safety policy."""

    name: str

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:  # pragma: no cover - protocol
        ...


class BatteryFloorPolicy:
    """Imaging/pointing may not start below the operational floor."""

    name = "battery_floor"

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:
        if ctx.proposal.risk_class == RiskClass.READ:
            return PolicyResult(self.name, True, "read-only action")

        floor = ctx.settings.operational_battery_soc
        soc = ctx.state.power.battery_soc
        if soc < floor:
            return PolicyResult(
                self.name,
                False,
                f"battery state of charge {soc:.3f} is below the operational floor {floor:.3f}",
                {"battery_soc": soc, "operational_floor": floor},
            )
        return PolicyResult(self.name, True, "battery above operational floor", {"battery_soc": soc})


class ThermalLimitPolicy:
    """State-changing actions are refused at or above the thermal limit."""

    name = "thermal_limit"

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:
        if ctx.proposal.risk_class == RiskClass.READ:
            return PolicyResult(self.name, True, "read-only action")
        temp = ctx.state.thermal.temperature_k
        limit = ctx.state.thermal.limit_k
        if temp >= limit:
            return PolicyResult(
                self.name,
                False,
                f"temperature {temp:.1f} K is at or above the limit {limit:.1f} K",
                {"temperature_k": temp, "limit_k": limit},
            )
        return PolicyResult(self.name, True, "thermal margin available", {"temperature_k": temp})


class SafeModePolicy:
    """In safe mode only read-only actions are permitted (recovery is explicit)."""

    name = "safe_mode"

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:
        if ctx.state.mode != OperatingMode.SAFE:
            return PolicyResult(self.name, True, "not in safe mode")
        if ctx.proposal.risk_class == RiskClass.READ:
            return PolicyResult(self.name, True, "read-only action permitted in safe mode")
        return PolicyResult(
            self.name,
            False,
            "spacecraft is in safe mode; only read-only actions are permitted",
            {"mode": ctx.state.mode.value, "tool_name": ctx.proposal.tool_name},
        )


class PayloadAvailabilityPolicy:
    """Imaging requires a healthy, imaging-capable payload."""

    name = "payload_availability"

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:
        if ctx.proposal.tool_name != "capture_image":
            return PolicyResult(self.name, True, "not an imaging action")
        payload = ctx.state.payload
        if not payload.imaging_capable or payload.mode == PayloadMode.FAULT:
            return PolicyResult(
                self.name,
                False,
                "payload is not imaging-capable",
                {"payload_mode": payload.mode.value, "imaging_capable": payload.imaging_capable},
            )
        return PolicyResult(self.name, True, "payload available")


class TargetVisibilityPolicy:
    """Pointing and imaging are only permitted against known, visible targets."""

    name = "target_visibility"

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:
        tool = ctx.proposal.tool_name
        if tool not in ("capture_image", "point_spacecraft"):
            return PolicyResult(self.name, True, "not a targeting action")

        target_id = ctx.proposal.parameters.get("target_id")
        if not isinstance(target_id, str) or not target_id:
            return PolicyResult(self.name, False, "no target_id supplied", {"tool_name": tool})
        target = ctx.targets.get(target_id)
        if target is None:
            return PolicyResult(
                self.name, False, f"unknown target '{target_id}'", {"target_id": target_id}
            )

        visible = physics.target_visible(
            target.phase_rad, ctx.state.orbit.phase_rad, target.half_window_rad
        )
        if tool == "capture_image" and not visible:
            return PolicyResult(
                self.name,
                False,
                f"target '{target_id}' is outside its visibility window",
                {"target_id": target_id, "visible": False},
            )
        if tool == "capture_image" and ctx.state.payload.target_status == TargetStatus.NOT_VISIBLE:
            return PolicyResult(
                self.name,
                False,
                f"payload reports target '{target_id}' as not visible",
                {"target_id": target_id},
            )
        return PolicyResult(
            self.name, True, "target known", {"target_id": target_id, "visible": visible}
        )


class ActionBudgetPolicy:
    """A mission may not exceed its declared maximum number of actions."""

    name = "action_budget"

    def evaluate(self, ctx: PolicyContext) -> PolicyResult:
        if ctx.mission is None:
            return PolicyResult(self.name, True, "no mission context")
        limit = ctx.mission.constraints.max_actions
        if ctx.actions_so_far >= limit:
            return PolicyResult(
                self.name,
                False,
                f"mission action budget exhausted ({ctx.actions_so_far}/{limit})",
                {"actions_so_far": ctx.actions_so_far, "max_actions": limit},
            )
        return PolicyResult(
            self.name,
            True,
            f"action budget available ({ctx.actions_so_far}/{limit})",
            {"actions_so_far": ctx.actions_so_far, "max_actions": limit},
        )


def default_policies() -> list[SafetyPolicy]:
    """Return the deterministic Phase 1 policy set, in evaluation order."""
    return [
        SafeModePolicy(),
        ThermalLimitPolicy(),
        BatteryFloorPolicy(),
        PayloadAvailabilityPolicy(),
        TargetVisibilityPolicy(),
        ActionBudgetPolicy(),
    ]


#: Tools that may never be executed without human approval, regardless of risk
#: class. Kept explicit so the set is auditable and does not drift silently.
ALWAYS_HUMAN_APPROVAL_TOOLS: frozenset[str] = frozenset()
