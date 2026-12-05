"""Authenticated human operator identity & RBAC (docs/SECURITY.md §3.1–3.2).

Uses PBKDF2-HMAC-SHA256 for password storage and HMAC-SHA256 signed JWT tokens.
Never hard-codes production secrets; fails closed on missing/invalid/expired tokens.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from enum import Enum
from typing import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_db
from app.platform import orm
from app.platform.config import Settings
from app.platform.ids import new_ulid

_EPHEMERAL_DEV_SECRET: str = secrets.token_hex(32)
_PBKDF2_ITERATIONS = 120_000
_bearer_scheme = HTTPBearer(auto_error=False)


class OperatorRole(str, Enum):
    """Least-privilege operator roles (§6)."""

    VIEWER = "VIEWER"
    OPERATOR = "OPERATOR"
    ADMIN = "ADMIN"


class AuthenticatedOperator(BaseModel):
    """Verified human identity extracted from a validated bearer token."""

    model_config = ConfigDict(extra="forbid")

    operator_id: str
    username: str
    role: OperatorRole


def _resolve_signing_secret(settings: Settings) -> bytes:
    if settings.auth_secret:
        if len(settings.auth_secret) < 32 and settings.env.lower() not in {"development", "test", "dev"}:
            raise RuntimeError("ORBITX_AUTH_SECRET must be at least 32 characters in non-dev environments")
        return settings.auth_secret.encode("utf-8")
    if settings.env.lower() in {"development", "test", "dev"}:
        return _EPHEMERAL_DEV_SECRET.encode("utf-8")
    raise RuntimeError("ORBITX_AUTH_SECRET must be set outside development/test")


def validate_security_config(settings: Settings) -> None:
    """Fail closed at startup if production security prerequisites are missing."""
    _resolve_signing_secret(settings)


def hash_password(password: str) -> str:
    """Hash ``password`` with a random 16-byte salt using PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of ``password`` against ``stored_hash``."""
    try:
        scheme, iter_s, salt_hex, dk_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except Exception:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(
    *,
    operator_id: str,
    username: str,
    role: OperatorRole,
    settings: Settings,
    ttl_s: int | None = None,
) -> str:
    """Issue a signed HS256 JWT for an authenticated operator."""
    now = int(time.time())
    exp = now + (ttl_s if ttl_s is not None else settings.auth_token_ttl_s)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": operator_id,
        "username": username,
        "role": role.value,
        "iat": now,
        "exp": exp,
        "jti": new_ulid(),
    }
    signing_input = (
        f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
        f"{_b64url_encode(json.dumps(payload, separators=(',', ':')).encode('utf-8'))}"
    )
    sig = hmac.new(
        _resolve_signing_secret(settings),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_b64url_encode(sig)}"


def verify_access_token(token: str, settings: Settings) -> dict:
    """Verify HS256 JWT signature and expiration. Raises ValueError on any failure."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed token")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(
        _resolve_signing_secret(settings),
        signing_input,
        hashlib.sha256,
    ).digest()
    actual_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise ValueError("invalid signature")

    header = json.loads(_b64url_decode(header_b64))
    if header.get("alg") != "HS256":
        raise ValueError("unsupported algorithm")
    payload = json.loads(_b64url_decode(payload_b64))
    if int(payload.get("exp", 0)) <= int(time.time()):
        raise ValueError("token expired")
    return payload


def get_current_operator(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_app_settings),
    session: Session = Depends(get_db),
) -> AuthenticatedOperator:
    """Authenticate caller from Bearer JWT and verify active operator row in DB."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = verify_access_token(credentials.credentials, settings)
        operator_id = str(claims["sub"])
        role = OperatorRole(str(claims["role"]))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"invalid or expired credentials: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    row = session.execute(
        select(orm.OperatorRow).where(orm.OperatorRow.operator_id == operator_id)
    ).scalar_one_or_none()
    if row is None or not row.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="operator account inactive or not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if OperatorRole(row.role) != role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="operator role mismatch",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AuthenticatedOperator(
        operator_id=row.operator_id,
        username=row.username,
        role=OperatorRole(row.role),
    )


def require_roles(*allowed_roles: OperatorRole) -> Callable[..., AuthenticatedOperator]:
    """Enforce server-side least-privilege RBAC."""
    allowed = frozenset(allowed_roles)

    def _checker(
        operator: AuthenticatedOperator = Depends(get_current_operator),
    ) -> AuthenticatedOperator:
        if operator.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"role '{operator.role.value}' is not permitted for this operation",
            )
        return operator

    return _checker
