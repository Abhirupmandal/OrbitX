"""Phase 4C.1 Reliability, Security & Failure Injection Tests (§3, §4, §7, §9)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.approvals.service import ApprovalService
from app.platform import orm
from app.platform.config import Settings, get_settings
from app.platform.db import get_session_factory, reset_engine
from app.platform.events import EventBus, utc_now_iso
from app.security.auth import (
    OperatorRole,
    create_access_token,
    hash_password,
    validate_security_config,
)
from app.security.bootstrap import bootstrap_admin


@pytest.fixture()
def hardened_client(tmp_path, monkeypatch):
    db_file = tmp_path / "hardened.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    reset_application()

    app = create_app()
    with TestClient(app) as client:
        factory = get_session_factory(get_application().settings)
        with factory() as session:
            now = utc_now_iso()
            for uname, role, active in (
                ("viewer1", OperatorRole.VIEWER, True),
                ("operator1", OperatorRole.OPERATOR, True),
                ("disabled1", OperatorRole.OPERATOR, False),
            ):
                session.add(
                    orm.OperatorRow(
                        operator_id=f"op-{uname}",
                        username=uname,
                        password_hash=hash_password("StrongPass123!"),
                        role=role.value,
                        is_active=active,
                        created_at=now,
                    )
                )
            session.commit()
        yield client
    reset_application()
    reset_engine()
    get_settings.cache_clear()


def test_production_startup_rejects_missing_or_short_secret() -> None:
    with pytest.raises(RuntimeError, match="ORBITX_AUTH_SECRET"):
        validate_security_config(Settings(env="production", auth_secret=None))
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        validate_security_config(Settings(env="production", auth_secret="short-secret"))
    # Valid 32+ char secret passes
    validate_security_config(Settings(env="production", auth_secret="x" * 32))


def test_jwt_security_edge_cases(hardened_client: TestClient) -> None:
    settings = get_application().settings

    # 1. Expired token rejected (401)
    expired = create_access_token(
        operator_id="op-operator1",
        username="operator1",
        role=OperatorRole.OPERATOR,
        settings=settings,
        ttl_s=-10,
    )
    assert (
        hardened_client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )

    # 2. Malformed token rejected (401)
    assert (
        hardened_client.get("/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code
        == 401
    )

    # 3. Token signed with different secret rejected (401)
    other_token = create_access_token(
        operator_id="op-operator1",
        username="operator1",
        role=OperatorRole.OPERATOR,
        settings=Settings(env="test", auth_secret="different-secret-key-at-least-32-chars!!"),
    )
    assert (
        hardened_client.get("/auth/me", headers={"Authorization": f"Bearer {other_token}"}).status_code
        == 401
    )

    # 4. Disabled operator cannot login or use a token (401)
    assert (
        hardened_client.post(
            "/auth/login", json={"username": "disabled1", "password": "StrongPass123!"}
        ).status_code
        == 401
    )
    disabled_tok = create_access_token(
        operator_id="op-disabled1",
        username="disabled1",
        role=OperatorRole.OPERATOR,
        settings=settings,
    )
    assert (
        hardened_client.get("/auth/me", headers={"Authorization": f"Bearer {disabled_tok}"}).status_code
        == 401
    )


def test_admin_bootstrap_security(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "boot.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()

    with pytest.raises(ValueError, match="at least 12 characters"):
        bootstrap_admin(username="admin", password="short")

    admin_id = bootstrap_admin(username="rootadmin", password="VeryStrongAdminPassword123!")
    assert admin_id

    # Second bootstrap without allow_additional fails closed
    with pytest.raises(RuntimeError, match="already exists"):
        bootstrap_admin(username="admin2", password="VeryStrongAdminPassword123!")

    reset_engine()
    get_settings.cache_clear()


def test_crash_reconciliation_for_stuck_executing_approval(hardened_client: TestClient) -> None:
    login_resp = hardened_client.post(
        "/auth/login", json={"username": "operator1", "password": "StrongPass123!"}
    )
    hdr = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}
    proposal = hardened_client.post("/ai/propose", json={"spacecraft_id": "SC-1"}).json()["proposal"]
    approval_id = hardened_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=hdr
    ).json()["approval_id"]
    assert hardened_client.post(f"/approvals/{approval_id}/approve", headers=hdr).status_code == 200

    # Simulate process crash mid-execution leaving status=EXECUTING in DB
    factory = get_session_factory(get_application().settings)
    with factory() as session:
        row = session.get(orm.ApprovalRequestRow, approval_id)
        assert row is not None
        row.status = "EXECUTING"
        session.commit()

    # Re-executing a crashed EXECUTING approval must fail closed (409)
    assert hardened_client.post(f"/approvals/{approval_id}/execute", headers=hdr).status_code == 409

    # Explicit operator reconciliation transitions EXECUTING -> EXECUTION_FAILED
    rec_resp = hardened_client.post(
        f"/approvals/{approval_id}/reconcile",
        json={"reason": "process crashed before gate completion"},
        headers=hdr,
    )
    assert rec_resp.status_code == 200
    assert rec_resp.json()["status"] == "EXECUTION_FAILED"
    assert "crashed" in rec_resp.json()["failure_reason"]


def test_event_publication_failure_does_not_corrupt_execution(
    hardened_client: TestClient, monkeypatch
) -> None:
    login_resp = hardened_client.post(
        "/auth/login", json={"username": "operator1", "password": "StrongPass123!"}
    )
    hdr = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}
    proposal = hardened_client.post("/ai/propose", json={"spacecraft_id": "SC-1"}).json()["proposal"]
    approval_id = hardened_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=hdr
    ).json()["approval_id"]
    assert hardened_client.post(f"/approvals/{approval_id}/approve", headers=hdr).status_code == 200

    # Inject event publication failure on post-execution EXECUTION_COMPLETED event
    orig_emit = EventBus.emit

    def _broken_emit(self, event_type, *args, **kwargs):
        if getattr(event_type, "value", str(event_type)) == "EXECUTION_COMPLETED":
            raise RuntimeError("simulated event bus outage")
        return orig_emit(self, event_type, *args, **kwargs)

    monkeypatch.setattr(EventBus, "emit", _broken_emit)

    exec_resp = hardened_client.post(f"/approvals/{approval_id}/execute", headers=hdr)
    assert exec_resp.status_code == 200
    assert exec_resp.json()["executed"] is True
    assert exec_resp.json()["approval"]["status"] == "EXECUTED"
    assert isinstance(ApprovalService, type)
