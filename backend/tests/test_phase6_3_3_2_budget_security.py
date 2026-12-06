"""Phase 6.3.3.2 Hardware Budget Security & Trace Verification Tests (10 cases)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.ai.routing import SERVER_APPROVED_HARDWARE_BUDGET, HardwareBudget, ModelRegistry, clamp_hardware_budget
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_session_factory, reset_engine
from app.platform.events import utc_now_iso
from app.security.auth import OperatorRole, hash_password


def test_clamp_hardware_budget_1_to_6_unit() -> None:
    # 1. Normal limits preserved
    normal = HardwareBudget(max_tokens=1024, max_inference_time_s=10.0, max_concurrent_requests=1)
    eff1, req1, eff1_d = clamp_hardware_budget(normal)
    assert eff1.max_tokens == 1024
    assert eff1.max_inference_time_s == 10.0
    assert req1 is not None and eff1_d["max_tokens"] == 1024

    # 2-5. Excessive tokens, inference time, concurrency, RAM/VRAM/context/remote clamped
    excessive = HardwareBudget(
        max_vram_mb=999_999,
        max_ram_mb=999_999,
        max_context_size=131_072,
        max_model_calls=500,
        max_inference_time_s=3600.0,
        max_tokens=500_000,
        max_concurrent_requests=64,
        allow_remote=True,
    )
    eff2, _, _ = clamp_hardware_budget(excessive)
    assert eff2.max_vram_mb == SERVER_APPROVED_HARDWARE_BUDGET.max_vram_mb
    assert eff2.max_ram_mb == SERVER_APPROVED_HARDWARE_BUDGET.max_ram_mb
    assert eff2.max_context_size == SERVER_APPROVED_HARDWARE_BUDGET.max_context_size
    assert eff2.max_model_calls == SERVER_APPROVED_HARDWARE_BUDGET.max_model_calls
    assert eff2.max_inference_time_s == SERVER_APPROVED_HARDWARE_BUDGET.max_inference_time_s
    assert eff2.max_tokens == SERVER_APPROVED_HARDWARE_BUDGET.max_tokens
    assert eff2.max_concurrent_requests == SERVER_APPROVED_HARDWARE_BUDGET.max_concurrent_requests
    assert eff2.allow_remote is False

    # 6. Missing budget defaults to server ceiling
    eff_none, req_none, _ = clamp_hardware_budget(None)
    assert req_none is None
    assert eff_none == SERVER_APPROVED_HARDWARE_BUDGET


def test_api_budget_security_7_to_10_and_trace_persistence(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "phase6332.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    reset_application()

    api_app = create_app()
    with TestClient(api_app) as client:
        factory = get_session_factory(get_application().settings)
        with factory() as session:
            session.add(
                orm.OperatorRow(
                    operator_id="adm-6332",
                    username="adm6332",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.ADMIN.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                )
            )
            session.commit()

        tok = client.post("/auth/login", json={"username": "adm6332", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        hdr = {"Authorization": f"Bearer {tok}"}

        # 7. Invalid budget values rejected (422)
        assert (
            client.post(
                "/orchestration/run",
                json={"spacecraft_id": "SC-1", "hardware_budget": {"max_tokens": -5}},
                headers=hdr,
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/orchestration/run",
                json={"spacecraft_id": "SC-1", "hardware_budget": {"max_inference_time_s": 0}},
                headers=hdr,
            ).status_code
            == 422
        )

        # 8. ADMIN excessive budget is clamped server-side & Ollama unavailable falls back safely
        monkeypatch.setattr(ModelRegistry, "probe_ollama", lambda self: [])
        r_clamped = client.post(
            "/orchestration/run",
            json={
                "spacecraft_id": "SC-1",
                "enable_live_local_models": True,
                "hardware_budget": {
                    "max_tokens": 999_999,
                    "max_inference_time_s": 3600.0,
                    "max_concurrent_requests": 32,
                    "max_vram_mb": 999_999,
                    "max_ram_mb": 999_999,
                    "allow_remote": True,
                },
            },
            headers=hdr,
        )
        assert r_clamped.status_code == 200
        run_id_clamped = r_clamped.json()["trace"]["run_id"]
        traces_clamped = [
            t
            for t in client.get("/models/traces", headers=hdr).json()
            if t.get("orchestration_run_id") == run_id_clamped
        ]
        assert len(traces_clamped) >= 3
        t0 = traces_clamped[0]
        assert t0["requested_budget"]["max_tokens"] == 999_999
        assert t0["effective_budget"]["max_tokens"] == SERVER_APPROVED_HARDWARE_BUDGET.max_tokens
        assert t0["effective_budget"]["max_inference_time_s"] == SERVER_APPROVED_HARDWARE_BUDGET.max_inference_time_s
        assert t0["effective_budget"]["allow_remote"] is False
        assert "StrongPass123" not in str(t0)

        # 9. Concurrent orchestration requests enforce ceilings safely
        def _call_api(_i: int) -> int:
            return client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=hdr).status_code

        with ThreadPoolExecutor(max_workers=3) as pool:
            statuses = list(pool.map(_call_api, range(3)))
        assert all(s == 200 for s in statuses)

        # 10. Deterministic fallback after budget rejection (max_model_calls=1)
        r_bgt = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "hardware_budget": {"max_model_calls": 1, "max_tokens": 2000}},
            headers=hdr,
        )
        assert r_bgt.status_code == 200
        mt_bgt = r_bgt.json()["trace"]["model_traces"]
        assert any(mt.get("budget_exhaustion_reason") and mt.get("fallback_used") for mt in mt_bgt)

    reset_application()
    reset_engine()
    get_settings.cache_clear()
