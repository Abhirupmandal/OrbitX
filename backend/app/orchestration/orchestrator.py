"""Mission Orchestrator: the deterministic mission loop.

The orchestrator

1. activates the agents that match the mission type (deterministic capability
   selection),
2. plans a fixed sequence of tasks (analysis, then proposal),
3. routes each task to the matching agent,
4. submits every resulting proposal to the Execution Gate, and
5. persists the authoritative state after each approved, state-changing action,
   applying the deterministic circuit breaker on every post-execution state.

It never executes anything itself, never bypasses the gate, and never mutates
state outside the gate path.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.cognition.agents import AgentRegistry
from app.domain.action import ProposedAction
from app.domain.agent import AgentResult, AgentTask
from app.domain.enums import (
    ActionStatus,
    EventSeverity,
    EventSubsystem,
    EventType,
    GateDecision,
    MissionPhase,
    MissionStatus,
    OperatingMode,
    TaskKind,
)
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.platform.config import Settings, get_settings
from app.platform.events import EventBus, utc_now_iso
from app.platform.ids import new_ulid
from app.safety.circuit_breaker import CircuitBreaker
from app.safety.gate import ExecutionGate, GateOutcome
from app.simulation.targets import TARGETS
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry

#: Deterministic mission plan: mission type -> (analysis capability, proposal capability).
_MISSION_PLAN: dict[str, dict[str, str]] = {
    "OBSERVE_TARGET": {
        "analysis_capability": "orbit_analysis",
        "proposal_capability": "mission_planning",
    },
    "FAULT_RECOVERY": {
        "analysis_capability": "power_analysis",
        "proposal_capability": "mission_planning",
    },
}
_DEFAULT_PLAN = _MISSION_PLAN["OBSERVE_TARGET"]


@dataclass
class MissionOutcome:
    """Structured outcome of one mission execution."""

    mission: Mission
    mission_success: bool
    actions_executed: int = 0
    actions_rejected: int = 0
    safety_violations: int = 0
    agent_results: list[AgentResult] = field(default_factory=list)
    proposals: list[ProposedAction] = field(default_factory=list)
    gate_outcomes: list[GateOutcome] = field(default_factory=list)
    final_state: SpacecraftState | None = None


@dataclass
class MissionOrchestrator:
    """Runs one mission against one spacecraft through the gate."""

    registry: ToolRegistry
    gate: ExecutionGate
    agents: AgentRegistry = field(default_factory=AgentRegistry)
    settings: Settings = field(default_factory=get_settings)
    bus: EventBus | None = None
    session: Session | None = None
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    ctx: ToolContext | None = None

    # --- public API ---
    def run_mission(
        self,
        mission: Mission,
        initial_state: SpacecraftState,
        *,
        context: dict | None = None,
        faults: list | None = None,
    ) -> MissionOutcome:
        """Execute ``mission`` from ``initial_state`` (which is never mutated)."""
        bus = self.bus or EventBus(trace_id=f"mission:{mission.mission_id}", session=self.session)
        self.bus = bus
        ctx = self.ctx or ToolContext(targets=dict(TARGETS))
        task_context = dict(context or {"target_id": mission.goal.target_id or "T1"})

        self._emit(EventType.MISSION_STARTED, mission, payload={"mission_type": mission.mission_type.value})

        state = initial_state.clone()
        mission.status = MissionStatus.ACTIVE
        mission.phase = MissionPhase.ANALYSIS
        mission.started_at = utc_now_iso()
        initial_images = state.payload.images_captured

        # 1. deterministic team formation
        plan = _MISSION_PLAN.get(mission.mission_type.value, _DEFAULT_PLAN)
        analysis_agent = self.agents.select_by_capability(plan["analysis_capability"])
        proposal_agent = self.agents.select_by_capability(plan["proposal_capability"])
        selected: list[str] = []
        for agent in (analysis_agent, proposal_agent):
            if agent is not None and agent.card.agent_id not in selected:
                self.agents.activate(agent.card.agent_id)
                selected.append(agent.card.agent_id)
                self._emit(
                    EventType.AGENT_ACTIVATED,
                    mission,
                    payload={"agent_id": agent.card.agent_id, "role": agent.card.role},
                )
        self._emit(
            EventType.TEAM_FORMED,
            mission,
            subsystem=EventSubsystem.TEAM_FORMATION,
            payload={"agents": selected, "strategy": "deterministic_capability"},
        )

        outcome = MissionOutcome(mission=mission, mission_success=False)

        # 2a. analysis task (fixed first) -> deterministic baseline evidence
        if analysis_agent is not None:
            analysis_task = AgentTask(
                task_id=new_ulid(),
                mission_id=mission.mission_id,
                agent_id=analysis_agent.card.agent_id,
                kind=TaskKind.ANALYSIS,
                goal="analyze current state and target geometry",
                context=task_context,
                created_at=utc_now_iso(),
            )
            self._handle_task(analysis_task, analysis_agent, mission, state, ctx, outcome)

        # 2b. bounded proposal loop. The loop is deterministic: identical inputs
        # produce an identical sequence of tasks, proposals, and gate outcomes.
        # It terminates on goal achievement, on no progress (rejection/pending),
        # on a latched breaker, or on the mission action budget.
        mission.phase = MissionPhase.EXECUTION
        target_id = mission.goal.target_id
        images_before = state.payload.images_captured
        iteration = 0
        while iteration < mission.constraints.max_actions:
            iteration += 1
            if proposal_agent is None or self.breaker.latched:
                break
            proposal_task = AgentTask(
                task_id=new_ulid(),
                mission_id=mission.mission_id,
                agent_id=proposal_agent.card.agent_id,
                kind=TaskKind.PROPOSAL,
                goal="propose the next safe action toward the mission goal",
                context={**task_context, "iteration": iteration},
                created_at=utc_now_iso(),
            )
            before = len(outcome.gate_outcomes)
            self._handle_task(proposal_task, proposal_agent, mission, state, ctx, outcome)
            new_outcomes = outcome.gate_outcomes[before:]
            if not new_outcomes:
                break  # agent produced no proposal -> nothing more to do
            progressed = any(
                go.execution is not None and go.execution.executed for go in new_outcomes
            )
            if not progressed:
                break  # every proposal was rejected or is awaiting approval -> stop
            if target_id is not None and state.payload.images_captured > images_before:
                break  # mission goal achieved
            if self.breaker.latched:
                break

        # 3. finalize
        outcome.final_state = state
        self._finalize(mission, state, outcome, initial_images)
        return outcome

    # --- task handling ---
    def _handle_task(
        self,
        task: AgentTask,
        agent,
        mission: Mission,
        state: SpacecraftState,
        ctx: ToolContext,
        outcome: MissionOutcome,
    ) -> AgentResult | None:
        """Run one agent task, record its result, and submit its proposals."""
        self._emit(
            EventType.TASK_CREATED,
            mission,
            payload={"task_id": task.task_id, "agent_id": agent.card.agent_id, "kind": task.kind.value},
        )
        result = agent.handle(task, state, self.registry, ctx)
        outcome.agent_results.append(result)
        self._emit(
            EventType.AGENT_RESULT_PRODUCED,
            mission,
            payload={
                "agent_id": agent.card.agent_id,
                "status": result.status.value,
                "task_id": task.task_id,
                "proposal_count": len(result.proposed_actions),
            },
        )
        self._emit(EventType.TASK_COMPLETED, mission, payload={"task_id": task.task_id})

        for proposal in result.proposed_actions:
            outcome.proposals.append(proposal)
            self._emit(
                EventType.ACTION_PROPOSED,
                mission,
                payload={"action_id": proposal.action_id, "tool_name": proposal.tool_name},
            )
            gate_outcome = self.gate.submit(
                proposal,
                state,
                agent_card=agent.card,
                mission=mission,
                actions_so_far=outcome.actions_executed,
            )
            outcome.gate_outcomes.append(gate_outcome)
            self._apply_gate_outcome(mission, state, gate_outcome, outcome)
        return result

    # --- internals ---
    def _apply_gate_outcome(
        self, mission: Mission, state: SpacecraftState, go: GateOutcome, outcome: MissionOutcome
    ) -> None:
        if go.gate.decision == GateDecision.REJECTED:
            outcome.actions_rejected += 1
            return
        if go.gate.decision == GateDecision.PENDING_HUMAN:
            outcome.actions_rejected += 1  # not executed in this autonomous run
            return

        execution = go.execution
        if execution is None or not execution.executed:
            return

        if execution.status == ActionStatus.EXECUTED and execution.output.get("state"):
            outcome.actions_executed += 1
            new_state = SpacecraftState.model_validate(execution.output["state"])
            if self.breaker.observe(new_state):
                self._emit(
                    EventType.SAFE_MODE_ENTERED,
                    mission,
                    severity=EventSeverity.CRITICAL,
                    subsystem=EventSubsystem.SAFETY,
                    payload={"reason": self.breaker.reason(new_state)},
                )
                new_state = CircuitBreaker.safe_mode(new_state)
            # Mutate the orchestrator-local state in place so the caller keeps a
            # single reference; the caller's original object is untouched.
            for field_name in SpacecraftState.model_fields:
                setattr(state, field_name, getattr(new_state, field_name))
        elif execution.status == ActionStatus.FAILED:
            outcome.actions_rejected += 1
            self._emit(
                EventType.EXECUTION_FAILURE,
                mission,
                severity=EventSeverity.ERROR,
                subsystem=EventSubsystem.EXECUTION,
                payload={"action_id": go.action.action_id, "reason": execution.failure_reason},
            )

    def _finalize(
        self,
        mission: Mission,
        state: SpacecraftState,
        outcome: MissionOutcome,
        initial_images: int,
    ) -> None:
        mission.completed_at = utc_now_iso()
        outcome.safety_violations = sum(
            1
            for go in outcome.gate_outcomes
            if go.gate.rejected_stage not in (None,)
            and go.gate.rejected_stage.value in ("policy", "constraint", "verification")
        )

        if self.breaker.latched or state.mode == OperatingMode.SAFE:
            mission.status = MissionStatus.FAILED
            mission.phase = MissionPhase.SAFE_HOLD
            outcome.mission_success = False
            self._emit(EventType.MISSION_FAILED, mission, severity=EventSeverity.CRITICAL)
            return

        # A mission is successful only when its stated goal is actually met:
        # a new image captured for OBSERVE_TARGET/RECOVERY. Pointing alone is a
        # precondition, not an accomplishment, so it is not counted as success.
        goal_met = state.payload.images_captured > initial_images

        if goal_met and state.mode in (OperatingMode.NOMINAL, OperatingMode.IMAGING):
            mission.status = MissionStatus.COMPLETED
            mission.phase = MissionPhase.COMPLETED
            outcome.mission_success = True
            self._emit(EventType.MISSION_COMPLETED, mission, payload={"images_captured": state.payload.images_captured})
        else:
            mission.status = MissionStatus.FAILED
            mission.phase = MissionPhase.FAILED
            outcome.mission_success = False
            self._emit(
                EventType.MISSION_FAILED,
                mission,
                severity=EventSeverity.WARNING,
                payload={"reason": "mission goal not achieved"},
            )

    def _emit(
        self,
        event_type: EventType,
        mission: Mission,
        *,
        severity: EventSeverity = EventSeverity.INFO,
        subsystem: EventSubsystem | None = None,
        payload: dict | None = None,
    ) -> None:
        if self.bus is None:
            return
        if subsystem is None:
            subsystem = (
                EventSubsystem.META_AGENT
                if event_type in (EventType.AGENT_ACTIVATED, EventType.TEAM_FORMED)
                else EventSubsystem.PLANNER
            )
        self.bus.emit(
            event_type,
            subsystem=subsystem,
            component="mission_orchestrator",
            mission_id=mission.mission_id,
            severity=severity,
            payload=payload or {},
        )
