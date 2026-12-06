"""Phase 6.3.3.1 API Live-Model Accessibility, Authorization & Fallback Persistence Tests."""
from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from app.ai.routing import ModelRegistry
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_session_factory, reset_engine
from app.platform.events import utc_now_iso
from app.security.auth import OperatorRole, hash_password


def _setup_client(tmp_path, monkeypatch):
    db_file = tmp_path / "phase6331.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    reset_application()
    return create_app()


def _seed_users(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    factory = get_session_factory(get_application().settings)
    with factory() as session:
        session.add_all(
            [
                orm.OperatorRow(
                    operator_id="op-6331",
                    username="op6331",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.OPERATOR.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                ),
                orm.OperatorRow(
                    operator_id="adm-6331",
                    username="adm6331",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.ADMIN.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                ),
            ]
        )
        session.commit()
    op_tok = client.post("/auth/login", json={"username": "op6331", "password": "StrongPass123!"}).json()[
        "access_token"
    ]
    adm_tok = client.post("/auth/login", json={"username": "adm6331", "password": "StrongPass123!"}).json()[
        "access_token"
    ]
    return {"Authorization": f"Bearer {op_tok}"}, {"Authorization": f"Bearer {adm_tok}"}


def test_api_live_model_authorization_fallback_and_persistence(tmp_path, monkeypatch) -> None:
    api_app = _setup_client(tmp_path, monkeypatch)
    with TestClient(api_app) as client:
        op_hdr, adm_hdr = _seed_users(client)

        # 1. Default API invocation uses deterministic mode (not ollama)
        r_def = client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=op_hdr)
        assert r_def.status_code == 200
        traces_def = r_def.json()["trace"]["model_traces"]
        assert all(mt["provider"] != "ollama" for mt in traces_def)

        # 2. Unauthorized OPERATOR live-model activation is rejected (403) + bypass flag rejected (422)
        r_unauth = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "enable_live_local_models": True},
            headers=op_hdr,
        )
        assert r_unauth.status_code == 403
        r_bypass = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "bypass_semantic_validation": True},
            headers=adm_hdr,
        )
        assert r_bypass.status_code == 422

        # 3. Ollama unavailable produces safe fallback even for ADMIN opt-in
        monkeypatch.setattr(ModelRegistry, "probe_ollama", lambda self: [])
        r_unavail = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "enable_live_local_models": True},
            headers=adm_hdr,
        )
        assert r_unavail.status_code == 200
        assert all(mt["provider"] != "ollama" for mt in r_unavail.json()["trace"]["model_traces"])

        # 4. Authorized ADMIN opt-in with live Ollama response (mocked HTTP) runs semantic validation & persists
        def _mark_ready(self):
            from app.ai.routing import ModelAvailability

            self.set_availability("qwen2.5:1.5b-q4", ModelAvailability.READY)
            return ["qwen2.5:1.5b-q4"]

        monkeypatch.setattr(ModelRegistry, "probe_ollama", _mark_ready)

        class _ValidResp:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "message": {
                        "content": json.dumps(
                            {
                                "summary": "Nominal SC-1 state; pointing T1.",
                                "evidence_refs": [],  # Missing ref triggers semantic rejection -> fallback
                                "uncertainties": [],
                                "recommendation": "POINT_T1",
                                "refusal": False,
                                "refusal_reason": None,
                            }
                        )
                    },
                    "prompt_eval_count": 40,
                    "eval_count": 20,
                }

        orig_post = httpx.Client.post

        def _fake_ollama_post(self, url, *args, **kwargs):
            if "11434" in str(url):
                return _ValidResp()
            return orig_post(self, url, *args, **kwargs)

        monkeypatch.setattr(httpx.Client, "post", _fake_ollama_post)
        r_sem_rej = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "enable_live_local_models": True},
            headers=adm_hdr,
        )
        assert r_sem_rej.status_code == 200
        run_id_sem = r_sem_rej.json()["trace"]["run_id"]
        mr_sem = next(
            mt for mt in r_sem_rej.json()["trace"]["model_traces"] if mt["agent_id"] == "agent.mission_reasoning"
        )
        assert mr_sem["validation_result"] == "INVALID"
        assert mr_sem["fallback_used"] is True
        assert r_sem_rej.json()["proposal"]["requires_human_approval"] is True

        # 5. Model timeout produces safe fallback & ExecutionGate blocks unapproved execution
        def _timeout(self, url, *a, **k):
            if "11434" in str(url):
                raise httpx.ReadTimeout("simulated timeout")
            return orig_post(self, url, *a, **k)

        monkeypatch.setattr(httpx.Client, "post", _timeout)
        r_to = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "enable_live_local_models": True},
            headers=adm_hdr,
        )
        assert r_to.status_code == 200
        mr_to = next(
            mt for mt in r_to.json()["trace"]["model_traces"] if mt["agent_id"] == "agent.mission_reasoning"
        )
        assert mr_to["termination_outcome"] == "NATIVE_TIMEOUT"
        assert mr_to["fallback_used"] is True
        prop_id = r_to.json()["proposal"]["proposal_id"]
        assert client.post(f"/approvals/{prop_id}/execute", headers=adm_hdr).status_code != 200

        # 6. Model & fallback provenance persisted to /models/traces
        persisted = [
            t
            for t in client.get("/models/traces", headers=adm_hdr).json()
            if t.get("orchestration_run_id") == run_id_sem
        ]
        assert any(t["agent_id"] == "agent.mission_reasoning" and t["fallback_used"] is True for t in persisted)

    reset_application()
    reset_engine()
    get_settings.cache_clear()
