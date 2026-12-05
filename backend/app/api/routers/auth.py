"""Operator authentication endpoints (/auth/login, /auth/me, /auth/operators)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_db
from app.platform import orm
from app.platform.config import Settings
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.security.auth import (
    AuthenticatedOperator,
    OperatorRole,
    create_access_token,
    get_current_operator,
    hash_password,
    require_roles,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_token: str
    token_type: str = "bearer"
    expires_in_s: int
    operator: AuthenticatedOperator


class CreateOperatorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: OperatorRole = OperatorRole.VIEWER


class OperatorDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator_id: str
    username: str
    role: OperatorRole
    is_active: bool
    created_at: str


@router.post("/login", response_model=TokenResponse)
def login(
    req: LoginRequest,
    settings: Settings = Depends(get_app_settings),
    session: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticate an operator and return a signed bearer token."""
    row = session.execute(
        select(orm.OperatorRow).where(orm.OperatorRow.username == req.username)
    ).scalar_one_or_none()
    if row is None or not row.is_active or not verify_password(req.password, row.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    role = OperatorRole(row.role)
    token = create_access_token(
        operator_id=row.operator_id,
        username=row.username,
        role=role,
        settings=settings,
    )
    return TokenResponse(
        access_token=token,
        expires_in_s=settings.auth_token_ttl_s,
        operator=AuthenticatedOperator(
            operator_id=row.operator_id,
            username=row.username,
            role=role,
        ),
    )


@router.get("/me", response_model=AuthenticatedOperator)
def me(
    operator: AuthenticatedOperator = Depends(get_current_operator),
) -> AuthenticatedOperator:
    """Return the currently authenticated operator identity."""
    return operator


@router.post("/operators", response_model=OperatorDescriptor, status_code=201)
def create_operator(
    req: CreateOperatorRequest,
    _admin: AuthenticatedOperator = Depends(require_roles(OperatorRole.ADMIN)),
    session: Session = Depends(get_db),
) -> OperatorDescriptor:
    """Create a new operator account (ADMIN only)."""
    existing = session.execute(
        select(orm.OperatorRow).where(orm.OperatorRow.username == req.username)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="username already exists")

    now = utc_now_iso()
    row = orm.OperatorRow(
        operator_id=new_ulid(),
        username=req.username,
        password_hash=hash_password(req.password),
        role=req.role.value,
        is_active=True,
        created_at=now,
    )
    session.add(row)
    session.flush()
    return OperatorDescriptor(
        operator_id=row.operator_id,
        username=row.username,
        role=OperatorRole(row.role),
        is_active=row.is_active,
        created_at=row.created_at,
    )
