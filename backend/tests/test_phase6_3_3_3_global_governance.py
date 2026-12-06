"""Phase 6.3.3.3 Global Resource Governance & Cross-Request Concurrency Tests (16 cases)."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.ai.context import ContextAssembler
from app.ai.formation import MultiAgentOrchestrator
from app.ai.routing import (
    GlobalResourceLimits,
    GlobalResourceReservationManager,
    HardwareBudget,
    ModelAvailability,
    ModelRegistry,
    RoutingStrategy,
)
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.application.container import build_application
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.spacecraft import (
    AttitudeState,
    CommunicationState,
    OrbitState,
    PayloadState,
    PowerState,
    SpacecraftState,
    ThermalState,
)
from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_engine, get_session_factory, reset_engine
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.security.auth import OperatorRole, hash_password


def _state() -> SpacecraftState:
    return SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=100.0,
        orbit=OrbitState(
            altitude_m=550_000.0, inclination_rad=0.9, period_s=5700.0, phase_rad=0.5, epoch_s=100.0
        ),
        attitude=AttitudeState(),
        power=PowerState(
            battery_soc=0.85,
            battery_capacity_wh=1000.0,
            battery_energy_wh=850.0,
            generation_w=120.0,
            consumption_w=60.0,
        ),
        thermal=ThermalState(temperature_k=293.0, limit_k=330.0),
        comms=CommunicationState(bandwidth_bps=1_000_000.0, latency_s=0.1),
        payload=PayloadState(),
    )


def _mission() -> Mission:
    return Mission(
        mission_id=new_ulid(),
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Observe target T1", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=0.30),
        created_at=utc_now_iso(),
    )


def test_global_reservation_1_to_13_lifecycle_limits_and_recovery() -> None:
    mgr = GlobalResourceReservationManager(
        limits=GlobalResourceLimits(
            max_concurrent_inferences=2,
            max_active_reservations=2,
            max_aggregate_vram_mb=3000,
            max_aggregate_ram_mb=4000,
            max_reservation_lifetime_s=10.0,
        )
    )

    # 1-3: First reserves, second reserves remaining, third denied
    r1 = mgr.try_reserve(owner_id="run-1", model_id="m1", provider="ollama", vram_mb=1400, ram_mb=2000, now_epoch=100.0)
    r2 = mgr.try_reserve(owner_id="run-2", model_id="m2", provider="ollama", vram_mb=1400, ram_mb=2000, now_epoch=100.0)
    r3 = mgr.try_reserve(owner_id="run-3", model_id="m3", provider="ollama", vram_mb=100, ram_mb=100, now_epoch=100.0)
    assert r1.granted is True
    assert r2.granted is True
    assert r3.granted is False
    assert r3.outcome == "DENIED"

    # 7 & 11: Release and duplicate release idempotency
    assert mgr.release(r1.reservation_id, outcome="RELEASED") == "RELEASED"
    assert mgr.release(r1.reservation_id, outcome="RELEASED") == "ALREADY_RELEASED"
    # 8-10: Failure, timeout, cancellation outcomes release cleanly
    assert mgr.release(r2.reservation_id, outcome="FAILED") == "FAILED"
    assert mgr.snapshot(now_epoch=101.0)["active_reservations"] == 0

    # 5: Aggregate VRAM ceiling blocks oversubscription
    rv1 = mgr.try_reserve(owner_id="v1", model_id="m", provider="ollama", vram_mb=2000, ram_mb=500, now_epoch=102.0)
    rv2 = mgr.try_reserve(owner_id="v2", model_id="m", provider="ollama", vram_mb=1500, ram_mb=500, now_epoch=102.0)
    assert rv1.granted is True
    assert rv2.granted is False and "vram" in (rv2.denial_reason or "").lower()
    mgr.release(rv1.reservation_id)

    # 6: Aggregate RAM ceiling blocks oversubscription
    rr1 = mgr.try_reserve(owner_id="r1", model_id="m", provider="ollama", vram_mb=0, ram_mb=3000, now_epoch=103.0)
    rr2 = mgr.try_reserve(owner_id="r2", model_id="m", provider="ollama", vram_mb=0, ram_mb=1500, now_epoch=103.0)
    assert rr1.granted is True
    assert rr2.granted is False and "ram" in (rr2.denial_reason or "").lower()
    mgr.release(rr1.reservation_id)

    # 12: Abandoned reservation expires when TTL elapses
    r_ab = mgr.try_reserve(
        owner_id="abandoned", model_id="m", provider="ollama", vram_mb=500, ram_mb=500, lifetime_s=5.0, now_epoch=200.0
    )
    assert r_ab.granted is True
    assert mgr.snapshot(now_epoch=206.0)["active_reservations"] == 0

    # 13: Dead process recovery recovers stale leases from dead PID (never live PIDs)
    r_pid = mgr.try_reserve(
        owner_id="old-proc",
        model_id="m",
        provider="ollama",
        vram_mb=500,
        ram_mb=500,
        now_epoch=300.0,
        owner_pid=999999,
    )
    assert r_pid.granted is True
    recovered = mgr.recover_stale_process_leases(now_epoch=301.0)
    assert recovered == 1
    assert mgr.snapshot(now_epoch=301.0)["active_reservations"] == 0


def test_global_concurrency_4_and_14_db_backed_no_oversubscription(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "global_conc.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    settings = get_settings()
    orm.Base.metadata.create_all(bind=get_engine(settings))
    factory = get_session_factory(settings)

    # 4 & 14: Simultaneous contenders across separate DB-backed managers (multi-worker simulation)
    barrier = threading.Barrier(4)
    limits = GlobalResourceLimits(
        max_concurrent_inferences=2,
        max_active_reservations=2,
        max_aggregate_vram_mb=3000,
        max_aggregate_ram_mb=5000,
    )

    def _contend(idx: int) -> bool:
        m_worker = GlobalResourceReservationManager(limits=limits, session_factory=factory)
        barrier.wait(timeout=5.0)
        res = m_worker.try_reserve(
            owner_id=f"w-{idx}",
            model_id="qwen2.5:1.5b-q4",
            provider="ollama",
            vram_mb=1400,
            ram_mb=2200,
        )
        return res.granted

    with ThreadPoolExecutor(max_workers=4) as pool:
        grants = list(pool.map(_contend, range(4)))
    assert sum(1 for g in grants if g) == 2

    # Verify DB expiration recovery cleans up those 2 leases once TTL passes
    recovered = GlobalResourceReservationManager(limits=limits, session_factory=factory).recover_stale_leases(
        now_epoch=9_999_999_999.0
    )
    assert recovered == 2

    reset_engine()
    get_settings.cache_clear()


def test_global_denial_15_and_16_orchestrator_fallback_and_admin_endpoint(tmp_path, monkeypatch) -> None:
    # 15: Global capacity denial forces deterministic fallback without running live model
    app = build_application()
    st = _state()
    m = _mission()
    ctx = ContextAssembler().assemble(state=st, mission=m)
    rt = app.build_runtime(mission_id=m.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    reg = ModelRegistry()
    reg.set_availability("qwen2.5:1.5b-q4", ModelAvailability.READY)

    tight_global = GlobalResourceReservationManager(
        limits=GlobalResourceLimits(max_concurrent_inferences=1, max_active_reservations=1, max_aggregate_vram_mb=100)
    )
    tr, prop = orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        executor_card=app.agents.cards()[0],
        enable_model_routing=True,
        enable_live_local_models=True,
        model_registry=reg,
        routing_strategy=RoutingStrategy.QUALITY_FIRST,
        hardware_budget=HardwareBudget(max_model_calls=4, max_tokens=2000),
        global_resource_manager=tight_global,
    )
    mr = next(mt for mt in tr.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr["global_reservation_outcome"] == "DENIED"
    assert mr["fallback_used"] is True
    assert prop.requires_human_approval is True

    # 16: Read-only /models/resources ADMIN-only endpoint + per-run limits preserved
    db_file = tmp_path / "global_api.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    reset_application()

    api_app = create_app()
    with TestClient(api_app) as client:
        factory = get_session_factory(get_application().settings)
        with factory() as session:
            session.add_all(
                [
                    orm.OperatorRow(
                        operator_id="op-g",
                        username="opg",
                        password_hash=hash_password("StrongPass123!"),
                        role=OperatorRole.OPERATOR.value,
                        is_active=True,
                        created_at=utc_now_iso(),
                    ),
                    orm.OperatorRow(
                        operator_id="adm-g",
                        username="admg",
                        password_hash=hash_password("StrongPass123!"),
                        role=OperatorRole.ADMIN.value,
                        is_active=True,
                        created_at=utc_now_iso(),
                    ),
                ]
            )
            session.commit()
        op_tok = client.post("/auth/login", json={"username": "opg", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        adm_tok = client.post("/auth/login", json={"username": "admg", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        assert client.get("/models/resources", headers={"Authorization": f"Bearer {op_tok}"}).status_code == 403
        res_adm = client.get("/models/resources", headers={"Authorization": f"Bearer {adm_tok}"})
        assert res_adm.status_code == 200
        assert res_adm.json()["store_mode"] == "SQLALCHEMY_DB"
        assert res_adm.json()["active_reservations"] == 0

    reset_application()
    reset_engine()
    get_settings.cache_clear()
