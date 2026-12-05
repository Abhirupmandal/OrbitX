"""Phase 4C Human-in-the-Loop Approval & Controlled Execution Service."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.contracts import DecisionProposal
from app.application.container import Application
from app.application.twin_service import TwinService
from app.approvals.models import (
    VALID_APPROVAL_TRANSITIONS,
    ApprovalAuditRecord,
    ApprovalDecision,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStatus,
    ConflictError,
    DecisionKind,
    compute_proposal_hash,
)
from app.approvals.policy import ApprovalPolicyEngine, is_expired
from app.domain.action import ProposedAction
from app.domain.enums import (
    EventSeverity,
    EventSubsystem,
    EventType,
    GateDecision,
    LinkStatus,
    RiskClass,
    StateProvenance,
    ThermalStatus,
    UpdateKind,
)
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.spacecraft import SpacecraftState
from app.domain.twin import Provenance as TwinProvenance
from app.domain.twin import TwinStateUpdate
from app.platform import orm
from app.platform.config import Settings
from app.platform.errors import NotFoundError, ValidationFailure
from app.platform.events import EventBus, utc_now_iso
from app.platform.ids import new_ulid
from app.platform.logging import get_logger
from app.safety.gate import HumanApprovalContext
from app.security.auth import AuthenticatedOperator

_log = get_logger("orbitx.approvals")


@dataclass(frozen=True)
class ApprovalExecutionOutcome:
    """Result of Stage B controlled execution."""

    approval: ApprovalRequest
    executed: bool
    reason: str
    gate_decisions: list[dict[str, Any]]


class ApprovalService:
    """Deterministic two-stage HITL authorization and ExecutionGate orchestration."""

    def __init__(
        self,
        *,
        app: Application,
        twin_service: TwinService,
        settings: Settings,
        policy: ApprovalPolicy | None = None,
    ) -> None:
        self._app = app
        self._twin_service = twin_service
        self._settings = settings
        self._policy_engine = ApprovalPolicyEngine(app.registry, policy=policy)

    # --- helpers ---
    def _ensure_twin_state(self, spacecraft_id: str) -> tuple[SpacecraftState, int]:
        if not self._twin_service.has_twin(spacecraft_id):
            self._twin_service.engine_for(spacecraft_id)
        twin = self._twin_service.current(spacecraft_id)
        return twin.state.clone(), twin.version

    @staticmethod
    def _to_request(row: orm.ApprovalRequestRow) -> ApprovalRequest:
        data = dict(row.payload)
        data["status"] = ApprovalStatus(row.status)
        data["execution_idempotency_key"] = row.execution_idempotency_key
        data["state_version_at_approval"] = row.state_version_at_approval
        data["battery_soc_at_approval"] = row.battery_soc_at_approval
        data["operational_mode_at_approval"] = row.operational_mode_at_approval
        return ApprovalRequest.model_validate(data)

    @staticmethod
    def _assert_transition(current: ApprovalStatus, target: ApprovalStatus) -> None:
        if target not in VALID_APPROVAL_TRANSITIONS.get(current, frozenset()):
            raise ConflictError(
                f"invalid approval status transition: {current.value} -> {target.value}",
                details={"from": current.value, "to": target.value},
            )

    @staticmethod
    def _audit(
        session: Session,
        *,
        approval_id: str,
        proposal_id: str,
        event_type: str,
        actor: AuthenticatedOperator,
        from_status: str | None,
        to_status: str,
        proposal_hash: str,
        detail: dict[str, Any] | None = None,
        ts: str | None = None,
    ) -> None:
        now = ts or utc_now_iso()
        session.add(
            orm.ApprovalAuditRow(
                audit_id=new_ulid(),
                approval_id=approval_id,
                proposal_id=proposal_id,
                event_type=event_type,
                actor_id=actor.operator_id,
                actor_role=actor.role.value,
                from_status=from_status,
                to_status=to_status,
                proposal_hash=proposal_hash,
                detail=detail or {},
                timestamp=now,
            )
        )

    @staticmethod
    def _emit_event(
        session: Session,
        *,
        trace_id: str,
        mission_id: str,
        event_type: EventType,
        severity: EventSeverity = EventSeverity.INFO,
        payload: dict[str, Any] | None = None,
    ) -> None:
        try:
            bus = EventBus(trace_id=trace_id, session=session, persist=True)
            bus.emit(
                event_type,
                subsystem=EventSubsystem.SAFETY,
                component="approval_service",
                mission_id=mission_id,
                severity=severity,
                payload=payload or {},
            )
        except Exception:  # noqa: BLE001 - event emission failure must not corrupt committed execution state
            _log.exception("failed to emit event %s for mission %s", event_type.value, mission_id)

    def _load_proposal(self, session: Session, proposal_id: str) -> tuple[DecisionProposal, str]:
        row = session.get(orm.AiProposalRow, proposal_id)
        if row is None:
            raise NotFoundError(f"proposal '{proposal_id}' not found")
        proposal = DecisionProposal.model_validate(row.payload)
        return proposal, row.proposal_hash

    @staticmethod
    def persist_proposal(session: Session, proposal: DecisionProposal) -> DecisionProposal:
        """Persist an immutable-hashed DecisionProposal if not already stored."""
        p_hash = compute_proposal_hash(proposal)
        stamped = proposal.model_copy(update={"proposal_hash": p_hash})
        existing = session.get(orm.AiProposalRow, stamped.proposal_id)
        if existing is None:
            session.add(
                orm.AiProposalRow(
                    proposal_id=stamped.proposal_id,
                    proposal_version=stamped.proposal_version,
                    proposal_hash=p_hash,
                    mission_id=stamped.mission_id,
                    agent_id=stamped.agent_id,
                    validation_status=stamped.validation_status.value,
                    safety_status=stamped.safety_status.value,
                    payload=stamped.model_dump(mode="json"),
                    created_at=stamped.timestamp,
                )
            )
            session.flush()
        return stamped

    # --- queries ---
    def list_requests(
        self,
        session: Session,
        *,
        status_filter: ApprovalStatus | None = None,
        limit: int = 100,
    ) -> list[ApprovalRequest]:
        stmt = select(orm.ApprovalRequestRow)
        if status_filter is not None:
            stmt = stmt.where(orm.ApprovalRequestRow.status == status_filter.value)
        stmt = stmt.order_by(orm.ApprovalRequestRow.created_at.desc()).limit(max(1, min(limit, 500)))
        rows = session.execute(stmt).scalars()
        return [self._to_request(r) for r in rows]

    def get_request(self, session: Session, approval_id: str) -> ApprovalRequest:
        row = session.get(orm.ApprovalRequestRow, approval_id)
        if row is None:
            raise NotFoundError(f"approval '{approval_id}' not found")
        return self._to_request(row)

    def list_audit(self, session: Session, approval_id: str) -> list[ApprovalAuditRecord]:
        stmt = (
            select(orm.ApprovalAuditRow)
            .where(orm.ApprovalAuditRow.approval_id == approval_id)
            .order_by(orm.ApprovalAuditRow.timestamp.asc())
        )
        rows = session.execute(stmt).scalars()
        return [
            ApprovalAuditRecord(
                audit_id=r.audit_id,
                approval_id=r.approval_id,
                proposal_id=r.proposal_id,
                event_type=r.event_type,
                actor_id=r.actor_id,
                actor_role=r.actor_role,
                from_status=r.from_status,
                to_status=r.to_status,
                proposal_hash=r.proposal_hash,
                detail=r.detail,
                timestamp=r.timestamp,
            )
            for r in rows
        ]

    # --- Stage A: Create, Approve, Reject, Revoke ---
    def create_request(
        self,
        session: Session,
        *,
        proposal_id: str,
        actor: AuthenticatedOperator,
        ttl_s: int | None = None,
        idempotency_key: str | None = None,
        trace_id: str | None = None,
    ) -> ApprovalRequest:
        if idempotency_key:
            existing = session.execute(
                select(orm.ApprovalRequestRow).where(
                    orm.ApprovalRequestRow.idempotency_key == idempotency_key
                )
            ).scalar_one_or_none()
            if existing is not None:
                return self._to_request(existing)

        proposal, stored_hash = self._load_proposal(session, proposal_id)
        if compute_proposal_hash(proposal) != stored_hash:
            raise ValidationFailure("proposal hash integrity mismatch")

        if not proposal.proposed_actions:
            raise ValidationFailure("cannot request approval for a proposal with no proposed actions")

        spacecraft_id = proposal.proposed_actions[0].spacecraft_id
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat().replace("+00:00", "Z")
        ttl = ttl_s if ttl_s is not None else self._settings.approval_ttl_s
        expires_iso = (now_dt + timedelta(seconds=ttl)).isoformat().replace("+00:00", "Z")

        safety_ref = (
            proposal.gate_evaluations[0].simulation_id
            if proposal.gate_evaluations
            else None
        )
        resolved_trace = trace_id or f"approval:{proposal.mission_id}"
        approval_id = new_ulid()
        req = ApprovalRequest(
            approval_id=approval_id,
            proposal_id=proposal.proposal_id,
            proposal_version=proposal.proposal_version,
            proposal_hash=stored_hash,
            mission_id=proposal.mission_id,
            spacecraft_id=spacecraft_id,
            requester_id=actor.operator_id,
            created_at=now_iso,
            expires_at=expires_iso,
            status=ApprovalStatus.PENDING,
            required_role="OPERATOR",
            safety_evaluation_ref=safety_ref,
            trace_id=resolved_trace,
            idempotency_key=idempotency_key,
        )
        session.add(
            orm.ApprovalRequestRow(
                approval_id=req.approval_id,
                proposal_id=req.proposal_id,
                proposal_version=req.proposal_version,
                proposal_hash=req.proposal_hash,
                mission_id=req.mission_id,
                spacecraft_id=req.spacecraft_id,
                requester_id=req.requester_id,
                status=req.status.value,
                required_role=req.required_role,
                safety_evaluation_ref=req.safety_evaluation_ref,
                trace_id=req.trace_id,
                idempotency_key=req.idempotency_key,
                created_at=req.created_at,
                expires_at=req.expires_at,
                payload=req.model_dump(mode="json"),
            )
        )
        self._audit(
            session,
            approval_id=req.approval_id,
            proposal_id=req.proposal_id,
            event_type=EventType.APPROVAL_REQUESTED.value,
            actor=actor,
            from_status=None,
            to_status=ApprovalStatus.PENDING.value,
            proposal_hash=stored_hash,
            detail={"expires_at": expires_iso},
            ts=now_iso,
        )
        self._emit_event(
            session,
            trace_id=resolved_trace,
            mission_id=req.mission_id,
            event_type=EventType.APPROVAL_REQUESTED,
            payload={
                "approval_id": req.approval_id,
                "proposal_id": req.proposal_id,
                "proposal_hash": stored_hash,
                "requester_id": actor.operator_id,
            },
        )
        session.flush()
        return req

    def approve(
        self,
        session: Session,
        *,
        approval_id: str,
        actor: AuthenticatedOperator,
        comment: str | None = None,
        reason: str = "operator approved",
    ) -> ApprovalRequest:
        row = session.get(orm.ApprovalRequestRow, approval_id)
        if row is None:
            raise NotFoundError(f"approval '{approval_id}' not found")

        current_status = ApprovalStatus(row.status)
        if is_expired(row.expires_at) and current_status == ApprovalStatus.PENDING:
            self._mark_expired(session, row, actor)
            raise ConflictError("approval request has expired")

        self._assert_transition(current_status, ApprovalStatus.APPROVED)

        proposal, stored_hash = self._load_proposal(session, row.proposal_id)
        live_hash = compute_proposal_hash(proposal)
        if live_hash != row.proposal_hash or live_hash != stored_hash:
            raise ValidationFailure("proposal hash mismatch; approval blocked")

        state, state_version = self._ensure_twin_state(row.spacecraft_id)
        policy_res = self._policy_engine.evaluate(
            proposal=proposal,
            state=state,
            actor_role=actor.role.value,
            expires_at=row.expires_at,
        )
        if not policy_res.allowed:
            raise ValidationFailure(f"approval policy rejected: {policy_res.reason}")

        now_iso = utc_now_iso()
        decision = ApprovalDecision(
            decision_id=new_ulid(),
            approval_id=row.approval_id,
            actor_id=actor.operator_id,
            actor_role=actor.role.value,
            decision=DecisionKind.APPROVE,
            timestamp=now_iso,
            comment=comment,
            proposal_hash_at_decision=live_hash,
            reason=reason,
        )
        session.add(
            orm.ApprovalDecisionRow(
                decision_id=decision.decision_id,
                approval_id=decision.approval_id,
                actor_id=decision.actor_id,
                actor_role=decision.actor_role,
                decision=decision.decision.value,
                proposal_hash_at_decision=decision.proposal_hash_at_decision,
                reason=decision.reason,
                comment=decision.comment,
                timestamp=decision.timestamp,
            )
        )

        # Atomic state transition PENDING -> APPROVED
        res = session.execute(
            update(orm.ApprovalRequestRow)
            .where(
                orm.ApprovalRequestRow.approval_id == approval_id,
                orm.ApprovalRequestRow.status == ApprovalStatus.PENDING.value,
            )
            .values(
                status=ApprovalStatus.APPROVED.value,
                state_version_at_approval=state_version,
                battery_soc_at_approval=state.power.battery_soc,
                operational_mode_at_approval=state.mode.value,
            )
        )
        if res.rowcount != 1:
            raise ConflictError("approval status changed concurrently")

        session.refresh(row)
        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=EventType.APPROVAL_GRANTED.value,
            actor=actor,
            from_status=ApprovalStatus.PENDING.value,
            to_status=ApprovalStatus.APPROVED.value,
            proposal_hash=live_hash,
            detail={"decision_id": decision.decision_id, "state_version": state_version},
            ts=now_iso,
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.APPROVAL_GRANTED,
            payload={
                "approval_id": row.approval_id,
                "proposal_id": row.proposal_id,
                "decision_id": decision.decision_id,
                "actor_id": actor.operator_id,
                "actor_role": actor.role.value,
            },
        )
        session.flush()
        return self._to_request(row)

    def reject(
        self,
        session: Session,
        *,
        approval_id: str,
        actor: AuthenticatedOperator,
        comment: str | None = None,
        reason: str = "operator rejected",
    ) -> ApprovalRequest:
        row = session.get(orm.ApprovalRequestRow, approval_id)
        if row is None:
            raise NotFoundError(f"approval '{approval_id}' not found")
        current_status = ApprovalStatus(row.status)
        self._assert_transition(current_status, ApprovalStatus.REJECTED)

        now_iso = utc_now_iso()
        decision = ApprovalDecision(
            decision_id=new_ulid(),
            approval_id=row.approval_id,
            actor_id=actor.operator_id,
            actor_role=actor.role.value,
            decision=DecisionKind.REJECT,
            timestamp=now_iso,
            comment=comment,
            proposal_hash_at_decision=row.proposal_hash,
            reason=reason,
        )
        session.add(
            orm.ApprovalDecisionRow(
                decision_id=decision.decision_id,
                approval_id=decision.approval_id,
                actor_id=decision.actor_id,
                actor_role=decision.actor_role,
                decision=decision.decision.value,
                proposal_hash_at_decision=decision.proposal_hash_at_decision,
                reason=decision.reason,
                comment=decision.comment,
                timestamp=decision.timestamp,
            )
        )
        row.status = ApprovalStatus.REJECTED.value
        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=EventType.APPROVAL_REJECTED.value,
            actor=actor,
            from_status=current_status.value,
            to_status=ApprovalStatus.REJECTED.value,
            proposal_hash=row.proposal_hash,
            detail={"decision_id": decision.decision_id, "reason": reason},
            ts=now_iso,
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.APPROVAL_REJECTED,
            severity=EventSeverity.WARNING,
            payload={
                "approval_id": row.approval_id,
                "proposal_id": row.proposal_id,
                "actor_id": actor.operator_id,
                "reason": reason,
            },
        )
        session.flush()
        return self._to_request(row)

    def revoke(
        self,
        session: Session,
        *,
        approval_id: str,
        actor: AuthenticatedOperator,
        reason: str = "operator revoked",
    ) -> ApprovalRequest:
        row = session.get(orm.ApprovalRequestRow, approval_id)
        if row is None:
            raise NotFoundError(f"approval '{approval_id}' not found")
        current_status = ApprovalStatus(row.status)
        self._assert_transition(current_status, ApprovalStatus.REVOKED)
        row.status = ApprovalStatus.REVOKED.value
        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=EventType.APPROVAL_REVOKED.value,
            actor=actor,
            from_status=current_status.value,
            to_status=ApprovalStatus.REVOKED.value,
            proposal_hash=row.proposal_hash,
            detail={"reason": reason},
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.APPROVAL_REVOKED,
            severity=EventSeverity.WARNING,
            payload={"approval_id": row.approval_id, "actor_id": actor.operator_id, "reason": reason},
        )
        session.flush()
        return self._to_request(row)

    def reconcile(
        self,
        session: Session,
        *,
        approval_id: str,
        actor: AuthenticatedOperator,
        target_status: ApprovalStatus = ApprovalStatus.EXECUTION_FAILED,
        reason: str = "operator reconciled interrupted execution",
    ) -> ApprovalRequest:
        """Explicitly reconcile an approval stuck in EXECUTING after a process crash."""
        row = session.get(orm.ApprovalRequestRow, approval_id)
        if row is None:
            raise NotFoundError(f"approval '{approval_id}' not found")
        current_status = ApprovalStatus(row.status)
        if current_status != ApprovalStatus.EXECUTING:
            raise ConflictError(
                f"only EXECUTING approvals can be reconciled (current: {current_status.value})"
            )
        if target_status not in {ApprovalStatus.EXECUTION_FAILED, ApprovalStatus.SAFETY_REJECTED}:
            raise ValidationFailure("reconcile target_status must be EXECUTION_FAILED or SAFETY_REJECTED")

        payload_copy = dict(row.payload)
        payload_copy["status"] = target_status.value
        payload_copy["failure_reason"] = reason
        row.status = target_status.value
        row.payload = payload_copy

        ev_type = (
            EventType.EXECUTION_FAILED
            if target_status == ApprovalStatus.EXECUTION_FAILED
            else EventType.EXECUTION_REJECTED
        )
        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=ev_type.value,
            actor=actor,
            from_status=ApprovalStatus.EXECUTING.value,
            to_status=target_status.value,
            proposal_hash=row.proposal_hash,
            detail={"reconciled": True, "reason": reason},
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=ev_type,
            severity=EventSeverity.ERROR,
            payload={
                "approval_id": row.approval_id,
                "proposal_id": row.proposal_id,
                "reconciled": True,
                "reason": reason,
            },
        )
        session.flush()
        return self._to_request(row)

    def _mark_expired(
        self,
        session: Session,
        row: orm.ApprovalRequestRow,
        actor: AuthenticatedOperator,
    ) -> None:
        prev = row.status
        row.status = ApprovalStatus.EXPIRED.value
        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=EventType.APPROVAL_EXPIRED.value,
            actor=actor,
            from_status=prev,
            to_status=ApprovalStatus.EXPIRED.value,
            proposal_hash=row.proposal_hash,
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.APPROVAL_EXPIRED,
            severity=EventSeverity.WARNING,
            payload={"approval_id": row.approval_id, "proposal_id": row.proposal_id},
        )
        session.flush()

    # --- Stage B: Controlled Execution ---
    def execute(
        self,
        session: Session,
        *,
        approval_id: str,
        actor: AuthenticatedOperator,
        execution_idempotency_key: str | None = None,
    ) -> ApprovalExecutionOutcome:
        if actor.role.value not in {"OPERATOR", "ADMIN"}:
            raise ValidationFailure(f"role '{actor.role.value}' is not permitted to execute")

        # 1. Idempotent replay check
        if execution_idempotency_key:
            replayed = session.execute(
                select(orm.ApprovalRequestRow).where(
                    orm.ApprovalRequestRow.execution_idempotency_key == execution_idempotency_key
                )
            ).scalar_one_or_none()
            if replayed is not None:
                req = self._to_request(replayed)
                return ApprovalExecutionOutcome(
                    approval=req,
                    executed=req.status == ApprovalStatus.EXECUTED,
                    reason="idempotent replay: returning recorded execution outcome",
                    gate_decisions=(req.execution_result or {}).get("gate_decisions", []),
                )

        row = session.get(orm.ApprovalRequestRow, approval_id)
        if row is None:
            raise NotFoundError(f"approval '{approval_id}' not found")

        current_status = ApprovalStatus(row.status)
        if current_status != ApprovalStatus.APPROVED:
            raise ConflictError(
                f"approval must be APPROVED before execution (current: {current_status.value})"
            )

        if is_expired(row.expires_at):
            self._mark_expired(session, row, actor)
            raise ConflictError("approval has expired prior to execution")

        # 2. Atomic compare-and-set consumption: APPROVED -> EXECUTING
        cas = session.execute(
            update(orm.ApprovalRequestRow)
            .where(
                orm.ApprovalRequestRow.approval_id == approval_id,
                orm.ApprovalRequestRow.status == ApprovalStatus.APPROVED.value,
            )
            .values(
                status=ApprovalStatus.EXECUTING.value,
                execution_idempotency_key=execution_idempotency_key or new_ulid(),
            )
        )
        if cas.rowcount != 1:
            raise ConflictError("concurrent or duplicate execution attempt rejected")
        session.refresh(row)

        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.EXECUTION_REQUESTED,
            payload={"approval_id": row.approval_id, "actor_id": actor.operator_id},
        )

        # 3. Verify immutable proposal hash again
        proposal, stored_hash = self._load_proposal(session, row.proposal_id)
        live_hash = compute_proposal_hash(proposal)
        if live_hash != row.proposal_hash or live_hash != stored_hash:
            return self._fail_execution(
                session,
                row,
                actor=actor,
                target_status=ApprovalStatus.SAFETY_REJECTED,
                event_type=EventType.EXECUTION_REJECTED,
                reason="proposal hash mismatch at execution time",
            )

        # 4. Load latest decision record
        decision_row = session.execute(
            select(orm.ApprovalDecisionRow)
            .where(
                orm.ApprovalDecisionRow.approval_id == approval_id,
                orm.ApprovalDecisionRow.decision == DecisionKind.APPROVE.value,
            )
            .order_by(orm.ApprovalDecisionRow.timestamp.desc())
        ).scalar_one_or_none()
        if decision_row is None:
            return self._fail_execution(
                session,
                row,
                actor=actor,
                target_status=ApprovalStatus.SAFETY_REJECTED,
                event_type=EventType.EXECUTION_REJECTED,
                reason="no human approval decision record found",
            )

        # 5. Re-read authoritative SpacecraftState & TOCTOU revalidation
        state, _ = self._ensure_twin_state(row.spacecraft_id)
        toctou_reason = self._check_toctou(state, row)
        if toctou_reason is not None:
            return self._fail_execution(
                session,
                row,
                actor=actor,
                target_status=ApprovalStatus.SAFETY_REJECTED,
                event_type=EventType.EXECUTION_REJECTED,
                reason=toctou_reason,
            )

        policy_res = self._policy_engine.evaluate(
            proposal=proposal,
            state=state,
            actor_role=actor.role.value,
            expires_at=row.expires_at,
        )
        if not policy_res.allowed:
            return self._fail_execution(
                session,
                row,
                actor=actor,
                target_status=ApprovalStatus.SAFETY_REJECTED,
                event_type=EventType.EXECUTION_REJECTED,
                reason=f"execution-time policy rejected: {policy_res.reason}",
            )

        # 6. Submit to deterministic ExecutionGate
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.EXECUTION_STARTED,
            payload={"approval_id": row.approval_id},
        )
        runtime = self._app.build_runtime(
            mission_id=row.mission_id,
            session=session,
            persist=True,
            human_approval_enabled=True,
        )
        executor_card = self._app.agents.cards()[0] if self._app.agents.cards() else None
        mission = Mission(
            mission_id=row.mission_id,
            spacecraft_id=row.spacecraft_id,
            goal=MissionGoal(objective=proposal.objective, target_id="T1"),
            constraints=MissionConstraints(min_battery_soc=self._settings.operational_battery_soc),
            created_at=proposal.timestamp,
        )
        human_ctx = HumanApprovalContext(
            approval_id=row.approval_id,
            decision_id=decision_row.decision_id,
            actor_id=decision_row.actor_id,
            actor_role=decision_row.actor_role,
            proposal_hash=live_hash,
            approved=True,
        )

        gate_decisions: list[dict[str, Any]] = []
        working_state = state.clone()

        for ref in proposal.proposed_actions:
            risk_class = (
                self._app.registry.get(ref.tool_name).risk_class
                if self._app.registry.has(ref.tool_name)
                else RiskClass.HIGH_RISK
            )
            action = ProposedAction(
                action_id=new_ulid(),
                mission_id=row.mission_id,
                spacecraft_id=ref.spacecraft_id,
                requesting_agent=executor_card.agent_id if executor_card else "operator",
                tool_name=ref.tool_name,
                parameters=dict(ref.parameters),
                expected_effects=list(ref.expected_effects),
                risk_class=risk_class,
                rationale=ref.rationale,
                confidence=proposal.confidence,
                requires_human_approval=True,
                timestamp=utc_now_iso(),
            )
            outcome = runtime.gate.submit(
                action,
                working_state,
                agent_card=executor_card,
                mission=mission,
                human_approval=human_ctx,
            )
            gate_decisions.append(outcome.gate.model_dump(mode="json"))

            if outcome.gate.decision != GateDecision.APPROVED:
                reason = outcome.gate.rejected_reason or f"gate decision: {outcome.gate.decision.value}"
                return self._fail_execution(
                    session,
                    row,
                    actor=actor,
                    target_status=ApprovalStatus.SAFETY_REJECTED,
                    event_type=EventType.EXECUTION_REJECTED,
                    reason=reason,
                    gate_decisions=gate_decisions,
                )

            if outcome.execution is None or not outcome.execution.executed:
                reason = (
                    outcome.execution.failure_reason
                    if outcome.execution
                    else "gate did not produce an execution result"
                )
                return self._fail_execution(
                    session,
                    row,
                    actor=actor,
                    target_status=ApprovalStatus.EXECUTION_FAILED,
                    event_type=EventType.EXECUTION_FAILED,
                    reason=reason or "execution failed",
                    gate_decisions=gate_decisions,
                )

            new_state_dict = outcome.execution.output.get("state")
            if isinstance(new_state_dict, dict):
                working_state = SpacecraftState.model_validate(new_state_dict)

        # 7. Apply authoritative state update to Digital Twin
        self._apply_executed_state_to_twin(row.spacecraft_id, working_state, approval_id=row.approval_id)

        payload_copy = dict(row.payload)
        payload_copy["status"] = ApprovalStatus.EXECUTED.value
        payload_copy["execution_result"] = {"gate_decisions": gate_decisions}
        row.status = ApprovalStatus.EXECUTED.value
        row.payload = payload_copy

        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=EventType.EXECUTION_COMPLETED.value,
            actor=actor,
            from_status=ApprovalStatus.EXECUTING.value,
            to_status=ApprovalStatus.EXECUTED.value,
            proposal_hash=live_hash,
            detail={"gate_decisions": gate_decisions},
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=EventType.EXECUTION_COMPLETED,
            payload={
                "approval_id": row.approval_id,
                "proposal_id": row.proposal_id,
                "actor_id": actor.operator_id,
            },
        )
        session.flush()
        return ApprovalExecutionOutcome(
            approval=self._to_request(row),
            executed=True,
            reason="executed via ExecutionGate",
            gate_decisions=gate_decisions,
        )

    def _check_toctou(self, state: SpacecraftState, row: orm.ApprovalRequestRow) -> str | None:
        if state.power.battery_soc < self._settings.operational_battery_soc:
            return (
                f"TOCTOU safety rejection: battery_soc {state.power.battery_soc:.3f} "
                f"is below operational floor {self._settings.operational_battery_soc:.3f}"
            )
        if ThermalStatus(state.thermal.status) != ThermalStatus.NOMINAL:
            return f"TOCTOU safety rejection: thermal status is {ThermalStatus(state.thermal.status).value}"
        if LinkStatus(state.comms.link_status) != LinkStatus.UP:
            return f"TOCTOU safety rejection: comms link is {LinkStatus(state.comms.link_status).value}"
        return None

    def _fail_execution(
        self,
        session: Session,
        row: orm.ApprovalRequestRow,
        *,
        actor: AuthenticatedOperator,
        target_status: ApprovalStatus,
        event_type: EventType,
        reason: str,
        gate_decisions: list[dict[str, Any]] | None = None,
    ) -> ApprovalExecutionOutcome:
        payload_copy = dict(row.payload)
        payload_copy["status"] = target_status.value
        payload_copy["failure_reason"] = reason
        payload_copy["execution_result"] = {"gate_decisions": gate_decisions or []}
        row.status = target_status.value
        row.payload = payload_copy

        self._audit(
            session,
            approval_id=row.approval_id,
            proposal_id=row.proposal_id,
            event_type=event_type.value,
            actor=actor,
            from_status=ApprovalStatus.EXECUTING.value,
            to_status=target_status.value,
            proposal_hash=row.proposal_hash,
            detail={"reason": reason, "gate_decisions": gate_decisions or []},
        )
        self._emit_event(
            session,
            trace_id=row.trace_id,
            mission_id=row.mission_id,
            event_type=event_type,
            severity=EventSeverity.ERROR,
            payload={
                "approval_id": row.approval_id,
                "proposal_id": row.proposal_id,
                "reason": reason,
            },
        )
        session.flush()
        return ApprovalExecutionOutcome(
            approval=self._to_request(row),
            executed=False,
            reason=reason,
            gate_decisions=gate_decisions or [],
        )

    def _apply_executed_state_to_twin(
        self,
        spacecraft_id: str,
        new_state: SpacecraftState,
        *,
        approval_id: str,
    ) -> None:
        engine = self._twin_service.engine_for(spacecraft_id)
        now_iso = utc_now_iso()
        update_obj = TwinStateUpdate(
            update_id=new_ulid(),
            spacecraft_id=spacecraft_id,
            kind=UpdateKind.EXECUTED,
            timestamp=now_iso,
            sim_time_s=new_state.sim_time_s,
            provenance=TwinProvenance(
                kind=StateProvenance.EXECUTED,
                source=approval_id,
                timestamp=now_iso,
            ),
            fields={
                "attitude.pointing_target": new_state.attitude.pointing_target,
                "attitude.q": new_state.attitude.q,
                "power.battery_soc": new_state.power.battery_soc,
                "power.battery_energy_wh": new_state.power.battery_energy_wh,
                "payload.images_captured": new_state.payload.images_captured,
            },
            source_id=approval_id,
        )
        engine.apply_state_update(update_obj)
