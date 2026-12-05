"""The Execution Gate: the only path from intent to effect.

The seven required stages are evaluated in order (docs/SAFETY.md §3):

1. ``schema``       — parameters validate against the tool's declared model.
2. ``permission``   — the requesting agent may call this tool at this risk class.
3. ``constraint``   — mission-level envelope (spacecraft match, action budget).
4. ``policy``       — deterministic safety policies.
5. ``simulation``   — lightweight prediction of the outcome.
6. ``verification`` — independent check of the prediction.
7. ``execution``    — apply the effect through the tool runtime.

A conditional ``human_approval`` stage sits immediately before ``execution`` and
converts the outcome to ``PENDING_HUMAN`` when approval is required.

The gate **fails closed**: the first failing stage rejects the action, no later
stage runs, and nothing is executed. Every stage outcome is recorded in a
:class:`GateResult` and emitted as an event.

Read-only actions short-circuit to approval after permission+constraint+policy:
they cannot affect authoritative state, so simulation/verification would only
add cost, not safety. This is an explicit, documented decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.domain.action import ExecutionResult, GateResult, ProposedAction, SafetyCheck
from app.domain.agent import AgentCard
from app.domain.enums import (
    ActionStatus,
    EventSeverity,
    EventSubsystem,
    EventType,
    GateDecision,
    GateStage,
    RiskClass,
)
from app.domain.mission import Mission
from app.domain.spacecraft import SpacecraftState
from app.platform.config import Settings, get_settings
from app.platform.events import EventBus, utc_now_iso
from app.platform.ids import new_ulid
from app.safety import permissions, policies, verification
from app.safety.policies import PolicyContext, SafetyPolicy
from app.simulation.service import SimulationService
from app.simulation.targets import TARGETS
from app.tools.contracts import ToolContext
from app.tools.registry import ToolRegistry


@dataclass(frozen=True)
class HumanApprovalContext:
    """Verified, authenticated human approval bound to an exact proposal hash (Phase 4C)."""

    approval_id: str
    decision_id: str
    actor_id: str
    actor_role: str
    proposal_hash: str
    approved: bool = True


@dataclass
class GateOutcome:
    """The full result of an execution attempt."""

    action: ProposedAction
    gate: GateResult
    execution: ExecutionResult | None = None


@dataclass
class ExecutionGate:
    """Deterministic, fail-closed Execution Gate."""

    registry: ToolRegistry
    simulation: SimulationService
    circuit_breaker: Any = None
    policies: list[SafetyPolicy] = field(default_factory=policies.default_policies)
    settings: Settings = field(default_factory=get_settings)
    bus: EventBus | None = None
    session: Session | None = None

    # --- public API ---
    def evaluate_only(
        self,
        proposal: ProposedAction,
        state: SpacecraftState,
        *,
        agent_card: AgentCard | None = None,
        mission: Mission | None = None,
        actions_so_far: int = 0,
    ) -> GateOutcome:
        """Run stages 1–7 without executing (used by dry-run tooling/API)."""
        return self._run(proposal, state, agent_card, mission, actions_so_far, execute=False)

    def submit(
        self,
        proposal: ProposedAction,
        state: SpacecraftState,
        *,
        agent_card: AgentCard | None = None,
        mission: Mission | None = None,
        actions_so_far: int = 0,
        human_approval: HumanApprovalContext | None = None,
    ) -> GateOutcome:
        """Run all stages and, if approved, execute the action.

        ``state`` is never mutated: on a successful execution the resulting state
        is returned in ``execution.output['state']`` and the caller persists it.
        """
        return self._run(
            proposal,
            state,
            agent_card,
            mission,
            actions_so_far,
            execute=True,
            human_approval=human_approval,
        )

    # --- internals ---
    def _run(
        self,
        proposal: ProposedAction,
        state: SpacecraftState,
        agent_card: AgentCard | None,
        mission: Mission | None,
        actions_so_far: int,
        *,
        execute: bool,
        human_approval: HumanApprovalContext | None = None,
    ) -> GateOutcome:
        checks: list[SafetyCheck] = []
        emitted: list[str] = []
        gate = GateResult(action_id=proposal.action_id, decision=GateDecision.REJECTED)

        def emit(
            event_type: EventType,
            *,
            severity: EventSeverity = EventSeverity.INFO,
            payload: dict[str, Any] | None = None,
        ) -> None:
            if self.bus is None:
                return
            event = self.bus.emit(
                event_type,
                subsystem=EventSubsystem.SAFETY if "SAFETY" in event_type.value else EventSubsystem.EXECUTION,
                component="execution_gate",
                mission_id=proposal.mission_id,
                severity=severity,
                payload={"action_id": proposal.action_id, "tool_name": proposal.tool_name, **(payload or {})},
            )
            emitted.append(event.event_id)

        emit(EventType.SAFETY_CHECK_STARTED, payload={"risk_class": proposal.risk_class.value})

        if self.circuit_breaker is not None and self.circuit_breaker.should_enter_safe_mode(state):
            # Latch the trip so the breaker stays tripped for the rest of the run,
            # even if the current state no longer violates the predicate (e.g. a
            # partial recovery between actions). observe() is idempotent.
            self.circuit_breaker.observe(state)
            check = SafetyCheck(
                stage=GateStage.CONSTRAINT,
                passed=False,
                reason="deterministic safe-mode trip is latched; normal actions are halted",
                detail={"trip_reason": self.circuit_breaker.reason(state)},
            )
            checks.append(check)
            return self._reject(proposal, gate, checks, check, emitted)

        # --- stage 1: schema ---
        spec, schema_check = self._check_schema(proposal)
        checks.append(schema_check)
        if not schema_check.passed:
            return self._reject(proposal, gate, checks, schema_check, emitted)
        assert spec is not None

        # --- stage 2: permission ---
        perm = permissions.evaluate_permission(
            agent_card=agent_card,
            tool_name=proposal.tool_name,
            risk_class=proposal.risk_class,
        )
        perm_check = SafetyCheck(
            stage=GateStage.PERMISSION, passed=perm.passed, reason=perm.reason, detail=dict(perm.detail)
        )
        checks.append(perm_check)
        if not perm_check.passed:
            return self._reject(proposal, gate, checks, perm_check, emitted)

        if (
            proposal.risk_class == RiskClass.READ
            and ToolRegistry.risk_rank(spec.risk_class) > ToolRegistry.risk_rank(RiskClass.READ)
        ):
            check = SafetyCheck(
                stage=GateStage.SCHEMA,
                passed=False,
                reason=(
                    f"tool '{proposal.tool_name}' is declared {spec.risk_class.value} but was "
                    f"submitted as {proposal.risk_class.value}"
                ),
                detail={"declared": spec.risk_class.value, "submitted": proposal.risk_class.value},
            )
            checks.append(check)
            return self._reject(proposal, gate, checks, check, emitted)

        # --- stage 3: constraint ---
        constraint_check = self._check_constraints(proposal, state, mission, actions_so_far)
        checks.append(constraint_check)
        if not constraint_check.passed:
            return self._reject(proposal, gate, checks, constraint_check, emitted)

        # --- stage 4: policy ---
        policy_check = self._check_policies(proposal, state, mission, agent_card, actions_so_far)
        checks.append(policy_check)
        if not policy_check.passed:
            return self._reject(proposal, gate, checks, policy_check, emitted)

        # --- read-only fast path ---
        if spec.read_only:
            approval_check = self._check_human_approval(proposal, spec.risk_class)
            checks.append(approval_check)
            if not approval_check.passed:
                return self._pending(proposal, gate, checks, emitted)
            gate.decision = GateDecision.APPROVED
            gate.checks = checks
            emit(
                EventType.SAFETY_APPROVED,
                payload={"stage": "read_only_fast_path", "read_only": True},
            )
            execution = None
            if execute:
                execution, extra = self._execute(proposal, state, emitted)
                gate.simulation_id = execution.output.get("simulation_id")
            return GateOutcome(action=proposal, gate=gate, execution=execution)

        # --- stage 5: simulation ---
        sim_check, simulation = self._check_simulation(proposal, state, mission)
        checks.append(sim_check)
        gate.simulation_id = simulation.simulation_id if simulation else None
        if not sim_check.passed:
            return self._reject(proposal, gate, checks, sim_check, emitted)

        # --- stage 6: verification ---
        verify_check = verification.verify_simulation(
            proposal=proposal,
            simulation=simulation,
            state=state,
            mission=mission,
            emergency_battery_soc=self.settings.emergency_battery_soc,
        )
        checks.append(verify_check)
        if not verify_check.passed:
            return self._reject(proposal, gate, checks, verify_check, emitted)

        # --- stage 7: human approval ---
        approval_check = self._check_human_approval(proposal, spec.risk_class, human_approval=human_approval)
        checks.append(approval_check)
        gate.human_approval_required = approval_check.stage == GateStage.HUMAN_APPROVAL
        if human_approval is not None and human_approval.approved:
            gate.human_approved = True
            gate.human_operator = human_approval.actor_id
        if not approval_check.passed:
            return self._pending(proposal, gate, checks, emitted)

        # --- stage 8: execution ---
        gate.decision = GateDecision.APPROVED
        gate.checks = checks
        emit(
            EventType.SAFETY_APPROVED,
            payload={
                "simulation_id": gate.simulation_id,
                "min_battery_soc": (simulation.safety_metrics.get("min_battery_soc") if simulation else None),
            },
        )
        execution = None
        if execute:
            execution, _ = self._execute(proposal, state, emitted)
        return GateOutcome(action=proposal, gate=gate, execution=execution)

    # --- stage helpers ---
    def _check_schema(self, proposal: ProposedAction):
        try:
            spec = self.registry.get(proposal.tool_name)
        except Exception as exc:  # noqa: BLE001 - unknown tool fails closed
            return None, SafetyCheck(
                stage=GateStage.SCHEMA,
                passed=False,
                reason=str(exc),
                detail={"tool_name": proposal.tool_name},
            )
        try:
            spec.parameters_model.model_validate(proposal.parameters)
        except ValidationError as exc:
            return spec, SafetyCheck(
                stage=GateStage.SCHEMA,
                passed=False,
                reason="parameters do not satisfy the tool schema",
                detail={"errors": exc.errors(include_url=False)},
            )
        return spec, SafetyCheck(
            stage=GateStage.SCHEMA, passed=True, reason="parameters valid", detail={"tool_name": spec.name}
        )

    def _check_constraints(
        self,
        proposal: ProposedAction,
        state: SpacecraftState,
        mission: Mission | None,
        actions_so_far: int,
    ) -> SafetyCheck:
        if mission is not None:
            if mission.spacecraft_id != state.spacecraft_id:
                return SafetyCheck(
                    stage=GateStage.CONSTRAINT,
                    passed=False,
                    reason=(
                        f"mission targets spacecraft '{mission.spacecraft_id}' but state is for "
                        f"'{state.spacecraft_id}'"
                    ),
                )
            if actions_so_far >= mission.constraints.max_actions:
                return SafetyCheck(
                    stage=GateStage.CONSTRAINT,
                    passed=False,
                    reason="mission action budget exhausted",
                    detail={"actions_so_far": actions_so_far, "max_actions": mission.constraints.max_actions},
                )
        if proposal.spacecraft_id != state.spacecraft_id:
            return SafetyCheck(
                stage=GateStage.CONSTRAINT,
                passed=False,
                reason=(
                    f"action targets spacecraft '{proposal.spacecraft_id}' but current state is for "
                    f"'{state.spacecraft_id}'"
                ),
            )
        return SafetyCheck(stage=GateStage.CONSTRAINT, passed=True, reason="mission envelope satisfied")

    def _check_policies(
        self,
        proposal: ProposedAction,
        state: SpacecraftState,
        mission: Mission | None,
        agent_card: AgentCard | None,
        actions_so_far: int,
    ) -> SafetyCheck:
        ctx = PolicyContext(
            proposal=proposal,
            state=state,
            mission=mission,
            agent_card=agent_card,
            actions_so_far=actions_so_far,
            settings=self.settings,
            targets=dict(TARGETS),
        )
        results = []
        for policy in self.policies:
            try:
                result = policy.evaluate(ctx)
            except Exception as exc:  # noqa: BLE001 - a failing policy must fail closed
                result = policies.PolicyResult(
                    policy=getattr(policy, "name", policy.__class__.__name__),
                    passed=False,
                    reason=f"policy raised: {exc}",
                )
            results.append(result)
            if not result.passed:
                return SafetyCheck(
                    stage=GateStage.POLICY,
                    passed=False,
                    reason=result.reason,
                    detail={"policy": result.policy, **result.detail},
                )
        return SafetyCheck(
            stage=GateStage.POLICY,
            passed=True,
            reason="all safety policies passed",
            detail={"policies": [r.policy for r in results]},
        )

    def _check_simulation(self, proposal: ProposedAction, state: SpacecraftState, mission: Mission | None):
        try:
            result = self.simulation.simulate_action(
                state,
                tool_name=proposal.tool_name,
                parameters=proposal.parameters,
                mission_id=proposal.mission_id,
                action_id=proposal.action_id,
                horizon_s=mission.constraints.max_duration_s if mission else None,
            )
        except Exception as exc:  # noqa: BLE001 - simulation failure fails closed
            return (
                SafetyCheck(
                    stage=GateStage.SIMULATION,
                    passed=False,
                    reason=f"simulation raised: {exc}",
                ),
                None,
            )
        if not result.ok:
            return (
                SafetyCheck(
                    stage=GateStage.SIMULATION,
                    passed=False,
                    reason=f"simulation failed (status={result.status.value})",
                    detail={"error": result.error},
                ),
                result,
            )
        return (
            SafetyCheck(
                stage=GateStage.SIMULATION,
                passed=True,
                reason="simulation completed",
                detail={
                    "simulation_id": result.simulation_id,
                    "safety_metrics": result.safety_metrics,
                },
            ),
            result,
        )

    def _check_human_approval(
        self,
        proposal: ProposedAction,
        risk_class: RiskClass,
        *,
        human_approval: HumanApprovalContext | None = None,
    ) -> SafetyCheck:
        required = (
            self.settings.human_approval_enabled
            and proposal.risk_class == RiskClass.HIGH_RISK
        ) or proposal.requires_human_approval
        if not required:
            return SafetyCheck(
                stage=GateStage.HUMAN_APPROVAL, passed=True, reason="human approval not required"
            )
        if human_approval is not None and human_approval.approved:
            return SafetyCheck(
                stage=GateStage.HUMAN_APPROVAL,
                passed=True,
                reason="authenticated human approval verified",
                detail={
                    "approval_id": human_approval.approval_id,
                    "decision_id": human_approval.decision_id,
                    "actor_id": human_approval.actor_id,
                    "actor_role": human_approval.actor_role,
                },
            )
        return SafetyCheck(
            stage=GateStage.HUMAN_APPROVAL,
            passed=False,
            reason="human approval required before execution",
            detail={"risk_class": proposal.risk_class.value},
        )

    def _execute(self, proposal: ProposedAction, state: SpacecraftState, emitted: list[str]):
        ctx = ToolContext(targets=TARGETS)
        result = self.registry.execute(proposal.tool_name, proposal.parameters, state, ctx)

        if not result.success:
            execution = ExecutionResult(
                action_id=proposal.action_id,
                accepted=True,
                simulated=True,
                verified=True,
                executed=False,
                status=ActionStatus.FAILED,
                failure_stage=GateStage.EXECUTION,
                failure_reason=(result.error or {}).get("message", "tool execution failed"),
                output={"tool_output": result.output, "error": result.error},
            )
            if self.bus is not None:
                ev = self.bus.emit(
                    EventType.EXECUTION_FAILURE,
                    subsystem=EventSubsystem.EXECUTION,
                    component="execution_gate",
                    mission_id=proposal.mission_id,
                    severity=EventSeverity.ERROR,
                    payload={"action_id": proposal.action_id, "error": result.error},
                )
                emitted.append(ev.event_id)
            self._persist_action(proposal, result.state, execution, GateDecision.APPROVED)
            return execution, emitted

        working = result.state if result.state is not None else state.clone()
        state_id = None
        if result.state_changed and self.session is not None:
            from app.platform import orm

            state_id = new_ulid()
            self.session.add(
                orm.SpacecraftStateRow(
                    state_id=state_id,
                    spacecraft_id=working.spacecraft_id,
                    mission_id=proposal.mission_id,
                    timestamp=working.timestamp,
                    payload=working.model_dump(mode="json"),
                )
            )

        execution = ExecutionResult(
            action_id=proposal.action_id,
            accepted=True,
            simulated=True,
            verified=True,
            executed=True,
            status=ActionStatus.EXECUTED,
            resulting_state_id=state_id,
            output={
                "tool_output": result.output,
                "state_changed": result.state_changed,
                "state": working.model_dump(mode="json"),
            },
        )
        if self.bus is not None:
            ev = self.bus.emit(
                EventType.ACTION_EXECUTED,
                subsystem=EventSubsystem.EXECUTION,
                component="execution_gate",
                mission_id=proposal.mission_id,
                payload={
                    "action_id": proposal.action_id,
                    "tool_name": proposal.tool_name,
                    "state_changed": result.state_changed,
                    "state_id": state_id,
                },
            )
            emitted.append(ev.event_id)

        self._persist_action(proposal, working, execution, GateDecision.APPROVED)
        return execution, emitted

    def _persist_action(
        self,
        proposal: ProposedAction,
        state: SpacecraftState,
        execution: ExecutionResult,
        decision: GateDecision,
    ) -> None:
        if self.session is None:
            return
        from app.platform import orm

        self.session.add(
            orm.ActionRow(
                action_id=proposal.action_id,
                mission_id=proposal.mission_id,
                spacecraft_id=proposal.spacecraft_id,
                tool_name=proposal.tool_name,
                risk_class=proposal.risk_class.value,
                status=execution.status.value,
                proposed=proposal.model_dump(mode="json"),
                gate={"decision": decision.value},
                result=execution.model_dump(mode="json"),
                created_at=proposal.timestamp,
                executed_at=utc_now_iso() if execution.executed else None,
            )
        )

    # --- terminal outcomes ---
    def _reject(
        self,
        proposal: ProposedAction,
        gate: GateResult,
        checks: list[SafetyCheck],
        failed: SafetyCheck,
        emitted: list[str],
    ) -> GateOutcome:
        gate.decision = GateDecision.REJECTED
        gate.checks = checks
        gate.rejected_stage = failed.stage
        gate.rejected_reason = failed.reason
        if self.bus is not None:
            ev = self.bus.emit(
                EventType.SAFETY_REJECTED,
                subsystem=EventSubsystem.SAFETY,
                component="execution_gate",
                mission_id=proposal.mission_id,
                severity=EventSeverity.WARNING,
                payload={
                    "action_id": proposal.action_id,
                    "tool_name": proposal.tool_name,
                    "stage": failed.stage.value,
                    "reason": failed.reason,
                },
            )
            emitted.append(ev.event_id)
        execution = ExecutionResult(
            action_id=proposal.action_id,
            accepted=False,
            status=ActionStatus.REJECTED,
            failure_stage=failed.stage,
            failure_reason=failed.reason,
            event_ids=emitted,
        )
        return GateOutcome(action=proposal, gate=gate, execution=execution)

    def _pending(
        self,
        proposal: ProposedAction,
        gate: GateResult,
        checks: list[SafetyCheck],
        emitted: list[str],
    ) -> GateOutcome:
        gate.decision = GateDecision.PENDING_HUMAN
        gate.checks = checks
        gate.human_approval_required = True
        return GateOutcome(
            action=proposal,
            gate=gate,
            execution=ExecutionResult(
                action_id=proposal.action_id,
                accepted=False,
                simulated=True,
                verified=True,
                executed=False,
                status=ActionStatus.PROPOSED,
                failure_stage=GateStage.HUMAN_APPROVAL,
                failure_reason="awaiting human approval",
                event_ids=emitted,
            ),
        )
