"""Deterministic Phase 1 agents.

Each agent:

* advertises an :class:`AgentCard` (identity, capabilities, allow-list, ceiling),
* handles an :class:`AgentTask` by *reading* state through the tool runtime,
* returns an :class:`AgentResult` containing **proposals only**.

Agents never execute, never mutate state, and never write events. All reasoning
is closed-form arithmetic over the current state, so every agent is fully
reproducible.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.action import ProposedAction
from app.domain.agent import AgentCard, AgentResult, AgentTask
from app.domain.enums import (
    AgentHealth,
    AgentStatus,
    OperatingMode,
    ResultStatus,
    RiskClass,
)
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry


class DeterministicAgent(ABC):
    """Base class for deterministic agents."""

    card: AgentCard

    def activate(self) -> None:
        self.card = self.card.model_copy(
            update={"status": AgentStatus.ACTIVE, "health": AgentHealth.HEALTHY}
        )

    def deactivate(self) -> None:
        self.card = self.card.model_copy(update={"status": AgentStatus.INACTIVE})

    @abstractmethod
    def handle(
        self,
        task: AgentTask,
        state: SpacecraftState,
        registry: ToolRegistry,
        ctx: ToolContext,
    ) -> AgentResult:
        """Return a structured, proposal-only result for ``task``."""

    # --- helpers ---
    def _read(self, registry: ToolRegistry, tool: str, params: dict, state: SpacecraftState, ctx: ToolContext):
        """Run a read-only tool and return its structured output (never raises)."""
        if not registry.has(tool):
            return {"error": "UNKNOWN_TOOL", "tool": tool}
        try:
            result = registry.execute(tool, params, state, ctx)
        except Exception as exc:  # noqa: BLE001 - reading must never break the agent
            return {"error": type(exc).__name__, "message": str(exc), "tool": tool}
        return result.output if result.success else {"error": result.error, "tool": tool}

    def _proposal(
        self,
        *,
        state: SpacecraftState,
        mission_id: str | None,
        tool_name: str,
        parameters: dict,
        expected_effects: list[str],
        risk_class: RiskClass,
        rationale: str,
        confidence: float,
    ) -> ProposedAction:
        return ProposedAction(
            action_id=new_ulid(),
            mission_id=mission_id,
            spacecraft_id=state.spacecraft_id,
            requesting_agent=self.card.agent_id,
            tool_name=tool_name,
            parameters=parameters,
            expected_effects=expected_effects,
            risk_class=risk_class,
            rationale=rationale,
            confidence=confidence,
            requires_human_approval=False,
            timestamp=utc_now_iso(),
        )

    def _result(
        self,
        *,
        task: AgentTask,
        status: ResultStatus,
        recommendation: str,
        proposals: list[ProposedAction] | None = None,
        evidence: dict | None = None,
        confidence: float | None = None,
        error: dict | None = None,
    ) -> AgentResult:
        return AgentResult(
            result_id=new_ulid(),
            task_id=task.task_id,
            agent_id=self.card.agent_id,
            status=status,
            recommendation=recommendation,
            proposed_actions=proposals or [],
            evidence=evidence or {},
            confidence=confidence,
            error=error,
        )


class MissionAgent(DeterministicAgent):
    """Plans observation execution: point at the target, then image it."""

    agent_id = "agent.mission"

    def __init__(self) -> None:
        self.card = AgentCard(
            agent_id=self.agent_id,
            name="Mission Agent",
            role="mission_planning",
            description="Deterministic observation planner (Phase 1 baseline).",
            capabilities=["mission_planning", "observation_execution"],
            allowed_tools=[
                "get_spacecraft_state",
                "check_target_visibility",
                "point_spacecraft",
                "capture_image",
            ],
            risk_ceiling=RiskClass.STATE_CHANGING,
            memory_read_scopes=["mission", "telemetry"],
            memory_write_scopes=[],
            model_configuration={"kind": "deterministic", "model": "none", "version": "phase1"},
            status=AgentStatus.ACTIVE,
            health=AgentHealth.HEALTHY,
        )

    def handle(self, task, state, registry, ctx) -> AgentResult:
        target_id = task.context.get("target_id") or "T1"
        visibility = self._read(
            registry, "check_target_visibility", {"target_id": target_id}, state, ctx
        )
        summary = self._read(registry, "get_spacecraft_state", {}, state, ctx)
        evidence = {"visibility": visibility, "state": summary}

        if state.mode in (OperatingMode.SAFE, OperatingMode.FAULT):
            return self._result(
                task=task,
                status=ResultStatus.SUCCEEDED,
                recommendation=(
                    f"spacecraft is in {state.mode.value} mode; withholding state-changing proposals"
                ),
                proposals=[],
                evidence=evidence,
                confidence=0.95,
            )

        if not visibility.get("visible"):
            return self._result(
                task=task,
                status=ResultStatus.SUCCEEDED,
                recommendation=(
                    f"target {target_id} is not visible "
                    f"({visibility.get('seconds_until_window')} s until the next window); deferring"
                ),
                proposals=[],
                evidence=evidence,
                confidence=0.9,
            )

        pointed = state.attitude.pointing_target == f"target:{target_id}"
        if pointed:
            return self._result(
                task=task,
                status=ResultStatus.SUCCEEDED,
                recommendation=f"target {target_id} is visible and pointed; capturing image",
                proposals=[
                    self._proposal(
                        state=state,
                        mission_id=task.mission_id,
                        tool_name="capture_image",
                        parameters={"target_id": target_id, "exposure_s": 1.0},
                        expected_effects=["payload.images_captured += 1", "payload.mode = IMAGING"],
                        risk_class=RiskClass.STATE_CHANGING,
                        rationale=f"Target {target_id} is inside its visibility window and the "
                        f"spacecraft is already pointed at it.",
                        confidence=0.92,
                    )
                ],
                evidence=evidence,
                confidence=0.92,
            )

        return self._result(
            task=task,
            status=ResultStatus.SUCCEEDED,
            recommendation=f"slewing to point at visible target {target_id}",
            proposals=[
                self._proposal(
                    state=state,
                    mission_id=task.mission_id,
                    tool_name="point_spacecraft",
                    parameters={"target_id": target_id},
                    expected_effects=[
                        f"attitude.pointing_target = target:{target_id}",
                        "payload.target_status updated",
                    ],
                    risk_class=RiskClass.STATE_CHANGING,
                    rationale=f"Target {target_id} is visible but the spacecraft is pointed elsewhere; "
                    f"slew is required before imaging.",
                    confidence=0.9,
                )
            ],
            evidence=evidence,
            confidence=0.9,
        )


class OrbitAgent(DeterministicAgent):
    """Provides read-only orbital analysis and visibility windows."""

    agent_id = "agent.orbit"

    def __init__(self) -> None:
        self.card = AgentCard(
            agent_id=self.agent_id,
            name="Orbit Agent",
            role="orbit_analysis",
            description="Deterministic orbital/geometry analyst (Phase 1 baseline).",
            capabilities=["orbit_analysis", "visibility_analysis"],
            allowed_tools=["get_spacecraft_state", "propagate_orbit", "check_target_visibility"],
            risk_ceiling=RiskClass.READ,
            memory_read_scopes=["telemetry"],
            memory_write_scopes=[],
            model_configuration={"kind": "deterministic", "model": "none", "version": "phase1"},
            status=AgentStatus.ACTIVE,
            health=AgentHealth.HEALTHY,
        )

    def handle(self, task, state, registry, ctx) -> AgentResult:
        target_id = task.context.get("target_id") or "T1"
        propagation = self._read(registry, "propagate_orbit", {"duration_s": 120.0}, state, ctx)
        visibility = self._read(
            registry, "check_target_visibility", {"target_id": target_id}, state, ctx
        )
        evidence = {"propagation": propagation, "visibility": visibility}
        visible_now = bool(visibility.get("visible"))
        return self._result(
            task=task,
            status=ResultStatus.SUCCEEDED,
            recommendation=(
                f"target {target_id} visible now" if visible_now else f"target {target_id} not visible now"
            ),
            proposals=[],
            evidence=evidence,
            confidence=0.88,
        )


class PowerAgent(DeterministicAgent):
    """Provides read-only power-budget analysis."""

    agent_id = "agent.power"

    def __init__(self) -> None:
        self.card = AgentCard(
            agent_id=self.agent_id,
            name="Power Agent",
            role="power_analysis",
            description="Deterministic power-budget analyst (Phase 1 baseline).",
            capabilities=["power_analysis"],
            allowed_tools=["get_spacecraft_state", "calculate_power"],
            risk_ceiling=RiskClass.READ,
            memory_read_scopes=["telemetry"],
            memory_write_scopes=[],
            model_configuration={"kind": "deterministic", "model": "none", "version": "phase1"},
            status=AgentStatus.ACTIVE,
            health=AgentHealth.HEALTHY,
        )

    def handle(self, task, state, registry, ctx) -> AgentResult:
        budget = self._read(
            registry, "calculate_power", {"duration_s": 120.0, "mode": "NOMINAL"}, state, ctx
        )
        floor = budget.get("operational_floor")
        min_soc = budget.get("predicted_min_soc")
        adequate = bool(budget.get("meets_operational_floor", False))
        recommendation = (
            "power budget supports planned operations"
            if adequate
            else f"power budget insufficient (min soc {min_soc} vs floor {floor}); recommend deferral"
        )
        return self._result(
            task=task,
            status=ResultStatus.SUCCEEDED,
            recommendation=recommendation,
            proposals=[],
            evidence={"power_budget": budget},
            confidence=0.9,
        )


class AgentRegistry:
    """Deterministic agent registry and capability-based selection.

    Phase 1 selection is a deterministic function of (capability, registered
    agents). Phase 5 replaces the *policy* here with dynamic team formation while
    keeping this interface stable.
    """

    def __init__(self, agents: list[DeterministicAgent] | None = None):
        agents = agents or [MissionAgent(), OrbitAgent(), PowerAgent()]
        self._agents: dict[str, DeterministicAgent] = {a.card.agent_id: a for a in agents}

    def get(self, agent_id: str) -> DeterministicAgent | None:
        return self._agents.get(agent_id)

    def all(self) -> list[DeterministicAgent]:
        return [self._agents[k] for k in sorted(self._agents)]

    def cards(self) -> list[AgentCard]:
        return [a.card for a in self.all()]

    def select_by_capability(self, capability: str) -> DeterministicAgent | None:
        """Return the lexicographically-first agent with ``capability`` (deterministic)."""
        matches = [a for a in self.all() if capability in a.card.capabilities]
        return matches[0] if matches else None

    def activate(self, agent_id: str) -> None:
        agent = self._agents.get(agent_id)
        if agent is not None:
            agent.activate()
