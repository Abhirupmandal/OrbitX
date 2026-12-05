"""Phase 4C Human-in-the-Loop Approval & Controlled Execution API endpoints."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_application, get_db, get_twin_service
from app.application.container import Application
from app.application.twin_service import TwinService
from app.approvals import (
    ApprovalAuditRecord,
    ApprovalExecutionOutcome,
    ApprovalRequest,
    ApprovalService,
    ApprovalStatus,
)
from app.approvals.models import ConflictError
from app.platform.config import Settings
from app.platform.errors import NotFoundError, ValidationFailure
from app.security import AuthenticatedOperator, OperatorRole, require_roles

router = APIRouter(prefix="/approvals", tags=["approvals"])


def get_approval_service(
    app: Application = Depends(get_application),
    twin_service: TwinService = Depends(get_twin_service),
    settings: Settings = Depends(get_app_settings),
) -> ApprovalService:
    return ApprovalService(app=app, twin_service=twin_service, settings=settings)


class CreateApprovalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(min_length=1, max_length=64)
    ttl_s: int | None = Field(default=None, gt=0, le=86400)
    idempotency_key: str | None = Field(default=None, max_length=128)


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=1000)
    reason: str = Field(default="", max_length=500)


class ExecuteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(default=None, max_length=128)


class ExecuteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval: ApprovalRequest
    executed: bool
    reason: str
    gate_decisions: list[dict[str, Any]] = Field(default_factory=list)


def _translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, NotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ValidationFailure):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@router.post("", response_model=ApprovalRequest, status_code=201)
def create_approval(
    body: CreateApprovalBody,
    idempotency_key_hdr: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ApprovalRequest:
    try:
        return svc.create_request(
            session,
            proposal_id=body.proposal_id,
            actor=actor,
            ttl_s=body.ttl_s,
            idempotency_key=body.idempotency_key or idempotency_key_hdr,
        )
    except (NotFoundError, ConflictError, ValidationFailure) as exc:
        raise _translate_error(exc) from exc


@router.get("", response_model=list[ApprovalRequest])
def list_approvals(
    status: ApprovalStatus | None = None,
    limit: int = 100,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> list[ApprovalRequest]:
    return svc.list_requests(session, status_filter=status, limit=limit)


@router.get("/{approval_id}", response_model=ApprovalRequest)
def get_approval(
    approval_id: str,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ApprovalRequest:
    try:
        return svc.get_request(session, approval_id)
    except NotFoundError as exc:
        raise _translate_error(exc) from exc


@router.get("/{approval_id}/audit", response_model=list[ApprovalAuditRecord])
def get_approval_audit(
    approval_id: str,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> list[ApprovalAuditRecord]:
    return svc.list_audit(session, approval_id)


@router.post("/{approval_id}/approve", response_model=ApprovalRequest)
def approve_request(
    approval_id: str,
    body: DecisionBody | None = None,
    actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ApprovalRequest:
    b = body or DecisionBody()
    try:
        return svc.approve(
            session,
            approval_id=approval_id,
            actor=actor,
            comment=b.comment,
            reason=b.reason or "operator approved",
        )
    except (NotFoundError, ConflictError, ValidationFailure) as exc:
        raise _translate_error(exc) from exc


@router.post("/{approval_id}/reject", response_model=ApprovalRequest)
def reject_request(
    approval_id: str,
    body: DecisionBody | None = None,
    actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ApprovalRequest:
    b = body or DecisionBody()
    try:
        return svc.reject(
            session,
            approval_id=approval_id,
            actor=actor,
            comment=b.comment,
            reason=b.reason or "operator rejected",
        )
    except (NotFoundError, ConflictError, ValidationFailure) as exc:
        raise _translate_error(exc) from exc


@router.post("/{approval_id}/revoke", response_model=ApprovalRequest)
def revoke_request(
    approval_id: str,
    body: DecisionBody | None = None,
    actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ApprovalRequest:
    b = body or DecisionBody()
    try:
        return svc.revoke(
            session,
            approval_id=approval_id,
            actor=actor,
            reason=b.reason or "operator revoked",
        )
    except (NotFoundError, ConflictError, ValidationFailure) as exc:
        raise _translate_error(exc) from exc


@router.post("/{approval_id}/execute", response_model=ExecuteResponse)
def execute_approval(
    approval_id: str,
    body: ExecuteBody | None = None,
    idempotency_key_hdr: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ExecuteResponse:
    b = body or ExecuteBody()
    try:
        outcome: ApprovalExecutionOutcome = svc.execute(
            session,
            approval_id=approval_id,
            actor=actor,
            execution_idempotency_key=b.idempotency_key or idempotency_key_hdr,
        )
        return ExecuteResponse(
            approval=outcome.approval,
            executed=outcome.executed,
            reason=outcome.reason,
            gate_decisions=outcome.gate_decisions,
        )
    except (NotFoundError, ConflictError, ValidationFailure) as exc:
        raise _translate_error(exc) from exc


@router.post("/{approval_id}/reconcile", response_model=ApprovalRequest)
def reconcile_approval(
    approval_id: str,
    body: DecisionBody | None = None,
    actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    svc: ApprovalService = Depends(get_approval_service),
    session: Session = Depends(get_db),
) -> ApprovalRequest:
    """Explicitly reconcile a stuck EXECUTING approval after process interruption."""
    b = body or DecisionBody()
    try:
        return svc.reconcile(
            session,
            approval_id=approval_id,
            actor=actor,
            reason=b.reason or "operator reconciled interrupted execution",
        )
    except (NotFoundError, ConflictError, ValidationFailure) as exc:
        raise _translate_error(exc) from exc
