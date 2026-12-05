"""Phase 6.1 Model Routing Integration & HardwareBudget Enforcement tests."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.ai.context import ContextAssembler
from app.ai.formation import ControlledAgentRegistry, MultiAgentOrchestrator
from app.ai.routing import (
    HardwareBudget,
    HardwareBudgetEnforcer,
    ModelAvailability,
    Phase6Evaluator,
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
from app.platform.db import get_session_factory, reset_engine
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


def test_orchestrator_integrates_model_assignment_and_preserves_permissions() -> None:
    app = build_application()
    st = _state()
    m = _mission()
    ctx = ContextAssembler().assemble(state=st, mission=m)
    rt = app.build_runtime(mission_id=m.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)

    # Routing enabled: only selected agents get model assignments, traces recorded
    tr_on, prop_on = orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        executor_card=app.agents.cards()[0],
        enable_model_routing=True,
    )
    assert set(tr_on.model_assignments.keys()) == set(tr_on.formation_plan.selected_agents)
    assert len(tr_on.model_traces) == len(tr_on.formation_plan.selected_agents)
    assert prop_on.requires_human_approval is True
    assert st.attitude.pointing_target == "nadir"  # Never mutated

    # Permissions & risk ceilings remain unchanged
    reg = ControlledAgentRegistry()
    for aid in tr_on.formation_plan.selected_agents:
        defn = reg.get(aid)
        assert defn is not None and defn.risk_ceiling == "READ"

    # Routing disabled: preserves deterministic-only behavior with zero model assignments/traces
    tr_off, _ = orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        executor_card=app.agents.cards()[0],
        enable_model_routing=False,
    )
    assert tr_off.model_assignments == {}
    assert tr_off.model_traces == []


def test_hardware_budget_enforcer_limits_and_release() -> None:
    enforcer = HardwareBudgetEnforcer(
        HardwareBudget(max_model_calls=2, max_tokens=1000, max_concurrent_requests=1)
    )

    r1 = enforcer.try_reserve(estimated_tokens=600)
    assert r1.granted is True

    # Concurrency limit (1) blocks second simultaneous reservation
    r_conc = enforcer.try_reserve(estimated_tokens=100)
    assert r_conc.granted is False
    assert "max_concurrent_requests=1" in (r_conc.exhaustion_reason or "")

    # Release reconciles actual tokens (500 instead of 600)
    snap = enforcer.release(r1, actual_tokens=500)
    assert snap["active_concurrent"] == 0
    assert snap["tokens_used"] == 500

    # Token limit blocks reservation exceeding remaining 500 tokens
    r_tok = enforcer.try_reserve(estimated_tokens=600)
    assert r_tok.granted is False
    assert "max_tokens=1000" in (r_tok.exhaustion_reason or "")

    # Second valid call succeeds
    r2 = enforcer.try_reserve(estimated_tokens=400)
    assert r2.granted is True
    enforcer.release(r2, actual_tokens=400)

    # Max model calls (2) blocks third call
    r_call = enforcer.try_reserve(estimated_tokens=50)
    assert r_call.granted is False
    assert "max_model_calls=2" in (r_call.exhaustion_reason or "")


def test_orchestrator_budget_exhaustion_and_assignment_failure_fallback(monkeypatch) -> None:
    app = build_application()
    st = _state()
    m = _mission()
    ctx = ContextAssembler().assemble(state=st, mission=m)
    rt = app.build_runtime(mission_id=m.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)

    # 1. Budget exhaustion (max_model_calls=1) forces fallback on remaining tasks
    tr_bgt, _ = orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        hardware_budget=HardwareBudget(max_model_calls=1, max_tokens=2000),
    )
    assert any(mt.get("budget_exhaustion_reason") for mt in tr_bgt.model_traces)
    assert any(mt.get("fallback_used") for mt in tr_bgt.model_traces)

    # 2. Assignment error falls back safely to deterministic baseline
    def _broken_assign(*args, **kwargs):
        raise RuntimeError("simulated assignment outage")

    monkeypatch.setattr(orch._meta, "assign_models", _broken_assign)
    tr_err, _ = orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
    )
    assert all(
        d.get("selected_model_id") == "orbitx-deterministic-baseline"
        for d in tr_err.model_assignments.values()
    )
    assert all(mt.get("fallback_used") is True for mt in tr_err.model_traces)


def test_concurrent_orchestrations_with_routing_and_trace_persistence(tmp_path, monkeypatch) -> None:
    app_core = build_application()

    def _run_one(_idx: int) -> int:
        st = _state()
        m = _mission()
        ctx = ContextAssembler().assemble(state=st, mission=m)
        rt = app_core.build_runtime(mission_id=m.mission_id, persist=False)
        orch = MultiAgentOrchestrator(tool_registry=app_core.registry)
        tr, _ = orch.run(context=ctx, state=st, mission=m, gate=rt.gate, tool_ctx=rt.ctx)
        return len(tr.model_traces)

    with ThreadPoolExecutor(max_workers=4) as pool:
        counts = list(pool.map(_run_one, range(6)))
    assert all(c >= 3 for c in counts)

    # Verify /orchestration/run persists ModelInferenceTraceRow to DB
    db_file = tmp_path / "phase61.db"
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
                    operator_id="op-61",
                    username="op61",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.OPERATOR.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                )
            )
            session.commit()

        tok = client.post("/auth/login", json={"username": "op61", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        hdr = {"Authorization": f"Bearer {tok}"}
        run_resp = client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=hdr)
        assert run_resp.status_code == 200
        run_id = run_resp.json()["trace"]["run_id"]

        traces_resp = client.get("/models/traces", headers=hdr)
        assert traces_resp.status_code == 200
        persisted = [t for t in traces_resp.json() if t.get("orchestration_run_id") == run_id]
        assert len(persisted) >= 3

    reset_application()
    reset_engine()
    get_settings.cache_clear()


def test_phase6_evaluator_orchestration_integration() -> None:
    summary = Phase6Evaluator().evaluate_orchestration_integration(trials=3)
    assert len(summary) == 3
    assert summary[0]["mode"] == "A_DETERMINISTIC_ONLY"
    assert summary[0]["model_traces_per_run"] == 0.0
    assert summary[1]["fallback_frequency"] == 1.0
    assert ModelAvailability.READY.value == "READY"
    assert RoutingStrategy.RESOURCE_CONSTRAINED.value == "RESOURCE_CONSTRAINED"
