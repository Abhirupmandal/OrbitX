"""Phase 6.3.3.4 Reservation Lease Recovery, Ownership & Real Multiprocess Tests (16 cases)."""
from __future__ import annotations

import multiprocessing
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy.exc import OperationalError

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


def _proc_a_worker(db_url: str, ev_reserved: Any, ev_allow_release: Any, out_q: Any) -> None:
    """Real OS child process A: acquires lease, waits for B recovery check, then releases."""
    import os

    os.environ["ORBITX_DATABASE_URL"] = db_url
    os.environ["ORBITX_ENV"] = "test"
    get_settings.cache_clear()
    reset_engine()
    factory = get_session_factory(get_settings())
    mgr_a = GlobalResourceReservationManager(
        limits=GlobalResourceLimits(max_concurrent_inferences=1, max_active_reservations=1),
        session_factory=factory,
    )
    res = mgr_a.try_reserve(
        owner_id="proc-a",
        model_id="qwen2.5:1.5b-q4",
        provider="ollama",
        vram_mb=1400,
        ram_mb=2200,
    )
    ev_reserved.set()
    ev_allow_release.wait(timeout=15.0)
    rel = mgr_a.release(res.reservation_id)
    out_q.put((res.granted, rel))


def _proc_b_worker(db_url: str) -> tuple[int, bool]:
    """Real OS child process B: runs startup recovery while A is alive, tries to reserve."""
    import os

    os.environ["ORBITX_DATABASE_URL"] = db_url
    os.environ["ORBITX_ENV"] = "test"
    get_settings.cache_clear()
    reset_engine()
    factory = get_session_factory(get_settings())
    mgr_b = GlobalResourceReservationManager(
        limits=GlobalResourceLimits(max_concurrent_inferences=1, max_active_reservations=1),
        session_factory=factory,
    )
    rec = mgr_b.recover_stale_leases()
    res_b = mgr_b.try_reserve(
        owner_id="proc-b",
        model_id="qwen2.5:1.5b-q4",
        provider="ollama",
        vram_mb=1400,
        ram_mb=2200,
    )
    return rec, res_b.granted


def test_real_os_multiprocess_live_lease_not_reclaimed(tmp_path, monkeypatch) -> None:
    """Real OS Process A vs Process B: B startup recovery must NOT reclaim live A's lease."""
    db_file = tmp_path / "mp_lease.db"
    db_url = f"sqlite:///{db_file}"
    get_settings.cache_clear()
    reset_engine()
    monkeypatch.setenv("ORBITX_DATABASE_URL", db_url)
    monkeypatch.setenv("ORBITX_ENV", "test")
    settings = get_settings()
    orm.Base.metadata.create_all(bind=get_engine(settings))

    ctx = multiprocessing.get_context("spawn")
    ev_reserved = ctx.Event()
    ev_allow_release = ctx.Event()
    out_q = ctx.Queue(maxsize=1)

    proc_a = ctx.Process(target=_proc_a_worker, args=(db_url, ev_reserved, ev_allow_release, out_q))
    proc_a.start()
    assert ev_reserved.wait(timeout=10.0) is True

    # Process B runs startup recovery while A is alive
    rec_b, granted_b = _proc_b_worker(db_url)
    assert rec_b == 0
    assert granted_b is False

    # Allow A to finish and release
    ev_allow_release.set()
    proc_a.join(timeout=10.0)
    granted_a, rel_a = out_q.get(timeout=2.0)
    assert granted_a is True
    assert rel_a == "RELEASED"

    # Capacity is now free
    mgr_main = GlobalResourceReservationManager(
        limits=GlobalResourceLimits(max_concurrent_inferences=1, max_active_reservations=1),
        session_factory=get_session_factory(get_settings()),
    )
    assert mgr_main.snapshot()["active_reservations"] == 0

    reset_engine()
    get_settings.cache_clear()


def test_lease_recovery_renewal_and_fail_closed_cases(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "lease_cases.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    settings = get_settings()
    orm.Base.metadata.create_all(bind=get_engine(settings))
    factory = get_session_factory(settings)

    limits = GlobalResourceLimits(
        max_concurrent_inferences=2,
        max_active_reservations=2,
        max_aggregate_vram_mb=3000,
        max_aggregate_ram_mb=5000,
        max_reservation_lifetime_s=10.0,
        max_lease_renewals=2,
    )

    # 1-2 & 16: Two managers sharing one DB + simultaneous reservation without oversubscription
    m1 = GlobalResourceReservationManager(limits=limits, session_factory=factory, instance_id="inst-1")
    m2 = GlobalResourceReservationManager(limits=limits, session_factory=factory, instance_id="inst-2")
    barrier = threading.Barrier(4)

    def _race(i: int) -> bool:
        mgr = m1 if i % 2 == 0 else m2
        barrier.wait(timeout=5.0)
        return mgr.try_reserve(
            owner_id=f"r-{i}", model_id="m", provider="ollama", vram_mb=1400, ram_mb=2000
        ).granted

    with ThreadPoolExecutor(max_workers=4) as pool:
        grants = list(pool.map(_race, range(4)))
    assert sum(1 for g in grants if g) == 2
    assert m1.recover_stale_leases(now_epoch=9_999_999_999.0) == 2

    # 3: Process B startup while Process A owns an active lease (live PID)
    r_live = m1.try_reserve(
        owner_id="live-a", model_id="m", provider="ollama", vram_mb=1000, ram_mb=1000, now_epoch=100.0
    )
    assert r_live.granted is True
    assert m2.recover_stale_leases(now_epoch=102.0) == 0
    assert m1.snapshot(now_epoch=102.0)["active_reservations"] == 1

    # 5: PID reuse / ambiguous ownership (live PID with different instance_id is NOT reclaimed)
    m_reused = GlobalResourceReservationManager(
        limits=limits, session_factory=factory, instance_id="inst-reused", pid_alive_fn=lambda _pid: True
    )
    assert m_reused.recover_stale_leases(now_epoch=102.0) == 0

    # 4 & 11: Dead PID recovery / process restart cleanup
    m_dead = GlobalResourceReservationManager(
        limits=limits, session_factory=factory, instance_id="inst-dead", pid_alive_fn=lambda _pid: False
    )
    assert m_dead.recover_stale_leases(now_epoch=103.0) == 1
    assert m1.snapshot(now_epoch=103.0)["active_reservations"] == 0

    # 6-9: Lease renewal (bounded to max_lease_renewals=2), ownership check, and expiration
    r_ren = m1.try_reserve(
        owner_id="long-inf", model_id="m", provider="ollama", vram_mb=1000, ram_mb=1000, lifetime_s=5.0, now_epoch=200.0
    )
    assert r_ren.granted is True
    # Wrong owner_instance_id cannot renew
    assert m2.renew(r_ren.reservation_id, owner_instance_id="inst-2", extend_s=10.0, now_epoch=204.0) is False
    # Valid owner renews past original 205.0 expiry (1st and 2nd)
    assert m1.renew(r_ren.reservation_id, owner_instance_id="inst-1", extend_s=10.0, now_epoch=204.0) is True
    assert m1.snapshot(now_epoch=208.0)["active_reservations"] == 1  # Still active past original 205.0!
    assert m1.renew(r_ren.reservation_id, owner_instance_id="inst-1", extend_s=10.0, now_epoch=208.0) is True
    # 3rd renewal exceeds max_lease_renewals=2 -> denied
    assert m1.renew(r_ren.reservation_id, owner_instance_id="inst-1", extend_s=10.0, now_epoch=210.0) is False
    # Expired lease cannot be resurrected
    assert m1.renew(r_ren.reservation_id, owner_instance_id="inst-1", extend_s=10.0, now_epoch=225.0) is False
    assert m1.snapshot(now_epoch=225.0)["active_reservations"] == 0

    # 10: Duplicate release idempotent
    r_dup = m1.try_reserve(owner_id="dup", model_id="m", provider="ollama", vram_mb=500, ram_mb=500, now_epoch=300.0)
    assert m1.release(r_dup.reservation_id, now_epoch=301.0) == "RELEASED"
    assert m1.release(r_dup.reservation_id, now_epoch=301.0) == "ALREADY_RELEASED"

    # 12-14: DB lock contention / transaction error fails closed (never grants unverified capacity)
    def _broken_session():
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))

    m_db_err = GlobalResourceReservationManager(limits=limits, session_factory=_broken_session)
    r_err = m_db_err.try_reserve(owner_id="err", model_id="m", provider="ollama", vram_mb=500, ram_mb=500)
    assert r_err.granted is False
    assert "global_governance_db_error" in (r_err.denial_reason or "")
    assert m_db_err.release("any-id") == "DB_ERROR"

    # 15: Reservation denial activates deterministic fallback in MultiAgentOrchestrator
    app = build_application()
    st = SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=100.0,
        orbit=OrbitState(altitude_m=550_000.0, inclination_rad=0.9, period_s=5700.0, phase_rad=0.5, epoch_s=100.0),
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
    m = Mission(
        mission_id="m-6334",
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Observe target T1", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=0.30),
        created_at=utc_now_iso(),
    )
    ctx = ContextAssembler().assemble(state=st, mission=m)
    rt = app.build_runtime(mission_id=m.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    reg = ModelRegistry()
    reg.set_availability("qwen2.5:1.5b-q4", ModelAvailability.READY)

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
        global_resource_manager=m_db_err,
    )
    mr = next(mt for mt in tr.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr["global_reservation_outcome"] == "DENIED"
    assert mr["fallback_used"] is True
    assert prop.requires_human_approval is True

    reset_engine()
    get_settings.cache_clear()
