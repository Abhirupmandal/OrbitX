"""Phase 4C Human-in-the-Loop Authorization & Controlled Execution tests (§16–17)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import get_application, get_twin_service, reset_application
from app.api.main import create_app
from app.approvals.models import ApprovalStatus
from app.approvals.service import ApprovalService
from app.domain.enums import LinkStatus, OperatingMode, StateProvenance, ThermalStatus, UpdateKind
from app.domain.twin import Provenance as TwinProvenance
from app.domain.twin import TwinStateUpdate
from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_session_factory, reset_engine
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.security.auth import OperatorRole, hash_password


@pytest.fixture()
def phase4c_client(tmp_path, monkeypatch):
    """Isolated FastAPI TestClient with seeded VIEWER, OPERATOR, and ADMIN accounts."""
    db_file = tmp_path / "phase4c.db"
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
            for uname, role in (
                ("viewer1", OperatorRole.VIEWER),
                ("operator1", OperatorRole.OPERATOR),
                ("admin1", OperatorRole.ADMIN),
            ):
                session.add(
                    orm.OperatorRow(
                        operator_id=f"op-{uname}",
                        username=uname,
                        password_hash=hash_password("StrongPass123!"),
                        role=role.value,
                        is_active=True,
                        created_at=now,
                    )
                )
            session.commit()
        yield client
    reset_application()
    reset_engine()
    get_settings.cache_clear()


def _login(client: TestClient, username: str) -> dict[str, str]:
    resp = client.post("/auth/login", json={"username": username, "password": "StrongPass123!"})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_proposal(client: TestClient) -> dict:
    resp = client.post("/ai/propose", json={"spacecraft_id": "SC-1", "objective": "Observe target T1"})
    assert resp.status_code == 200
    return resp.json()["proposal"]


def _set_twin_fields(fields: dict) -> None:
    twin_svc = get_twin_service()
    engine = twin_svc.engine_for("SC-1")
    now_iso = utc_now_iso()
    engine.apply_state_update(
        TwinStateUpdate(
            update_id=new_ulid(),
            spacecraft_id="SC-1",
            kind=UpdateKind.DERIVED,
            timestamp=now_iso,
            sim_time_s=engine.current.sim_time_s,
            provenance=TwinProvenance(
                kind=StateProvenance.ESTIMATED,
                source="test-fixture",
                timestamp=now_iso,
            ),
            fields=fields,
            source_id="test-fixture",
        )
    )


def test_demo_a_normal_approval_and_execution(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)

    req_resp = phase4c_client.post(
        "/approvals",
        json={"proposal_id": proposal["proposal_id"]},
        headers=op_hdr,
    )
    assert req_resp.status_code == 201
    approval_id = req_resp.json()["approval_id"]
    assert req_resp.json()["status"] == "PENDING"

    app_resp = phase4c_client.post(
        f"/approvals/{approval_id}/approve",
        json={"comment": "nominal pass"},
        headers=op_hdr,
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "APPROVED"

    exec_resp = phase4c_client.post(
        f"/approvals/{approval_id}/execute",
        json={"idempotency_key": "exec-demo-a-1"},
        headers=op_hdr,
    )
    assert exec_resp.status_code == 200
    body = exec_resp.json()
    assert body["executed"] is True
    assert body["approval"]["status"] == "EXECUTED"

    # Authoritative twin state updated
    state_resp = phase4c_client.get("/twin/SC-1/state")
    assert state_resp.status_code == 200
    assert state_resp.json()["state"]["attitude"]["pointing_target"] == "target:T1"

    # Audit trail & events recorded
    audit_resp = phase4c_client.get(f"/approvals/{approval_id}/audit", headers=op_hdr)
    assert audit_resp.status_code == 200
    events = [r["event_type"] for r in audit_resp.json()]
    assert events == ["APPROVAL_REQUESTED", "APPROVAL_GRANTED", "EXECUTION_COMPLETED"]


def test_demo_b_rejection_blocks_execution(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)
    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]

    rej = phase4c_client.post(
        f"/approvals/{approval_id}/reject",
        json={"reason": "unsafe geometry"},
        headers=op_hdr,
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"

    exec_resp = phase4c_client.post(
        f"/approvals/{approval_id}/execute",
        json={"idempotency_key": "exec-demo-b"},
        headers=op_hdr,
    )
    assert exec_resp.status_code == 409


def test_auth_and_rbac_enforcement(phase4c_client: TestClient) -> None:
    viewer_hdr = _login(phase4c_client, "viewer1")
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)

    # Unauthenticated requests fail closed (401)
    assert phase4c_client.post("/approvals", json={"proposal_id": proposal["proposal_id"]}).status_code == 401
    assert phase4c_client.get("/approvals").status_code == 401

    # Viewer cannot create, approve, reject, or execute (403)
    assert (
        phase4c_client.post("/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=viewer_hdr).status_code
        == 403
    )

    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]

    assert phase4c_client.get("/approvals", headers=viewer_hdr).status_code == 200
    assert phase4c_client.post(f"/approvals/{approval_id}/approve", headers=viewer_hdr).status_code == 403
    assert phase4c_client.post(f"/approvals/{approval_id}/reject", headers=viewer_hdr).status_code == 403
    assert phase4c_client.post(f"/approvals/{approval_id}/execute", headers=viewer_hdr).status_code == 403


def test_expired_proposal_and_expired_approval_blocked(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)
    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"], "ttl_s": 10}, headers=op_hdr
    ).json()["approval_id"]

    # Force expires_at into the past in DB
    factory = get_session_factory(get_application().settings)
    with factory() as session:
        row = session.get(orm.ApprovalRequestRow, approval_id)
        assert row is not None
        row.expires_at = "2020-01-01T00:00:00Z"
        session.commit()

    resp = phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr)
    assert resp.status_code == 409

    # Create a second approval, approve it, then expire it before execution
    approval_id_2 = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"], "ttl_s": 60}, headers=op_hdr
    ).json()["approval_id"]
    assert phase4c_client.post(f"/approvals/{approval_id_2}/approve", headers=op_hdr).status_code == 200
    with factory() as session:
        row2 = session.get(orm.ApprovalRequestRow, approval_id_2)
        assert row2 is not None
        row2.expires_at = "2020-01-01T00:00:00Z"
        session.commit()

    exec_resp = phase4c_client.post(f"/approvals/{approval_id_2}/execute", headers=op_hdr)
    assert exec_resp.status_code == 409


def test_modified_proposal_hash_mismatch_rejected(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)
    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]
    assert phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr).status_code == 200

    # Tamper with stored proposal parameters in DB after approval
    factory = get_session_factory(get_application().settings)
    with factory() as session:
        prow = session.get(orm.AiProposalRow, proposal["proposal_id"])
        assert prow is not None
        tampered = dict(prow.payload)
        tampered["proposed_actions"] = [
            {**tampered["proposed_actions"][0], "parameters": {"target_id": "T2"}}
        ]
        prow.payload = tampered
        session.commit()

    exec_resp = phase4c_client.post(f"/approvals/{approval_id}/execute", headers=op_hdr)
    assert exec_resp.status_code == 200
    assert exec_resp.json()["executed"] is False
    assert exec_resp.json()["approval"]["status"] == "SAFETY_REJECTED"
    assert "hash mismatch" in exec_resp.json()["reason"]


@pytest.mark.parametrize(
    ("fields", "expected_fragment"),
    [
        ({"power.battery_soc": 0.22}, "battery_soc"),
        ({"thermal.status": ThermalStatus.CRITICAL}, "thermal"),
        ({"comms.link_status": LinkStatus.DOWN}, "comms"),
        ({"mode": OperatingMode.SAFE}, "SAFE mode"),
    ],
)
def test_toctou_state_changes_block_execution(
    phase4c_client: TestClient, fields: dict, expected_fragment: str
) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)
    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]
    assert phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr).status_code == 200

    # State degrades after approval (TOCTOU)
    _set_twin_fields(fields)

    exec_resp = phase4c_client.post(f"/approvals/{approval_id}/execute", headers=op_hdr)
    assert exec_resp.status_code == 200
    body = exec_resp.json()
    assert body["executed"] is False
    assert body["approval"]["status"] == "SAFETY_REJECTED"
    assert expected_fragment in body["reason"]


def test_duplicate_idempotency_and_concurrent_execution_protection(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)

    # Duplicate approval request with same idempotency key returns same approval_id
    r1 = phase4c_client.post(
        "/approvals",
        json={"proposal_id": proposal["proposal_id"], "idempotency_key": "idem-req-1"},
        headers=op_hdr,
    )
    r2 = phase4c_client.post(
        "/approvals",
        json={"proposal_id": proposal["proposal_id"], "idempotency_key": "idem-req-1"},
        headers=op_hdr,
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["approval_id"] == r2.json()["approval_id"]
    approval_id = r1.json()["approval_id"]

    assert phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr).status_code == 200

    # Concurrent execution attempts: only one may execute
    def _exec_call(idx: int):
        return phase4c_client.post(
            f"/approvals/{approval_id}/execute",
            json={"idempotency_key": f"concurrent-{idx}"},
            headers=op_hdr,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_exec_call, [1, 2]))
    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 409]

    # Replaying the winning idempotency key does NOT execute a second time
    winner = next(r for r in results if r.status_code == 200)
    replay_key = winner.json()["approval"]["execution_idempotency_key"]
    replay_resp = phase4c_client.post(
        f"/approvals/{approval_id}/execute",
        json={"idempotency_key": replay_key},
        headers=op_hdr,
    )
    assert replay_resp.status_code == 200
    assert "idempotent replay" in replay_resp.json()["reason"]


def test_revoked_approval_cannot_execute(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)
    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]
    assert phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr).status_code == 200
    assert phase4c_client.post(f"/approvals/{approval_id}/revoke", headers=op_hdr).status_code == 200

    exec_resp = phase4c_client.post(f"/approvals/{approval_id}/execute", headers=op_hdr)
    assert exec_resp.status_code == 409


def test_unsupported_action_rejected_by_policy(phase4c_client: TestClient) -> None:
    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)

    # Replace tool_name with an unknown tool before persistence hash
    factory = get_session_factory(get_application().settings)
    with factory() as session:
        from app.ai.contracts import DecisionProposal
        from app.approvals.models import compute_proposal_hash

        row = session.get(orm.AiProposalRow, proposal["proposal_id"])
        assert row is not None
        p = DecisionProposal.model_validate(row.payload)
        p.proposed_actions[0].tool_name = "self_destruct_spacecraft"
        new_hash = compute_proposal_hash(p)
        row.payload = p.model_dump(mode="json")
        row.proposal_hash = new_hash
        session.commit()

    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]
    resp = phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr)
    assert resp.status_code == 422
    assert "unsupported or unknown tool" in resp.json()["detail"]


def test_ai_cannot_approve_or_execute_and_events_emitted(phase4c_client: TestClient) -> None:
    # Verify AI agent has no approval or execution methods and /events records Phase 4C events
    from app.ai.agents import MissionReasoningAgent

    agent = MissionReasoningAgent()
    assert agent.can_execute is False
    assert not hasattr(agent, "approve")
    assert not hasattr(agent, "execute")

    op_hdr = _login(phase4c_client, "operator1")
    proposal = _create_proposal(phase4c_client)
    approval_id = phase4c_client.post(
        "/approvals", json={"proposal_id": proposal["proposal_id"]}, headers=op_hdr
    ).json()["approval_id"]
    phase4c_client.post(f"/approvals/{approval_id}/approve", headers=op_hdr)
    phase4c_client.post(f"/approvals/{approval_id}/execute", headers=op_hdr)

    events_resp = phase4c_client.get("/events?limit=50")
    assert events_resp.status_code == 200
    types = {e["type"] for e in events_resp.json()}
    assert {
        "APPROVAL_REQUESTED",
        "APPROVAL_GRANTED",
        "EXECUTION_REQUESTED",
        "EXECUTION_STARTED",
        "EXECUTION_COMPLETED",
    }.issubset(types)

    # Verify no secret or password hash appears in approval audit records
    factory = get_session_factory(get_application().settings)
    with factory() as session:
        audits = list(session.execute(select(orm.ApprovalAuditRow)).scalars())
        for a in audits:
            assert "password" not in str(a.detail).lower()
            assert "token" not in str(a.detail).lower()
    assert ApprovalStatus.EXECUTED.value == "EXECUTED"
    assert isinstance(ApprovalService, type)
