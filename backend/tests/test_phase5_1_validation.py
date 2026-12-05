"""Phase 5.1 Dynamic Intelligence Validation, Concurrency & Failure Injection Tests."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.ai.context import ContextAssembler
from app.ai.formation import (
    ControlledAgentRegistry,
    MultiAgentOrchestrator,
    ResourceBudget,
    TaskDefinition,
    TaskDependencyGraph,
    TaskGraphValidationError,
    TaskStatus,
    TeamFormationStrategy,
    validate_capability_coverage,
)
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.application.container import build_application
from app.domain.enums import LinkStatus, ThermalStatus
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


def _state(
    *,
    battery_soc: float = 0.85,
    thermal_status: ThermalStatus = ThermalStatus.NOMINAL,
    link_status: LinkStatus = LinkStatus.UP,
    attitude_valid: bool = True,
) -> SpacecraftState:
    return SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=100.0,
        orbit=OrbitState(
            altitude_m=550_000.0,
            inclination_rad=0.9,
            period_s=5700.0,
            phase_rad=0.5,
            epoch_s=100.0,
        ),
        attitude=AttitudeState(valid=attitude_valid),
        power=PowerState(
            battery_soc=battery_soc,
            battery_capacity_wh=1000.0,
            battery_energy_wh=1000.0 * battery_soc,
            generation_w=120.0,
            consumption_w=60.0,
        ),
        thermal=ThermalState(
            temperature_k=345.0 if thermal_status != ThermalStatus.NOMINAL else 293.0,
            limit_k=330.0,
            status=thermal_status,
        ),
        comms=CommunicationState(link_status=link_status, bandwidth_bps=1_000_000.0, latency_s=0.1),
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


def test_dynamic_formation_scenarios_a_through_h() -> None:
    app = build_application()
    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    reg = ControlledAgentRegistry()

    # A: Nominal -> 3 agents (Mission, Orbit, Power)
    st_a = _state()
    m_a = _mission()
    rt_a = app.build_runtime(mission_id=m_a.mission_id, persist=False)
    tr_a, _ = orch.run(
        context=ContextAssembler().assemble(state=st_a, mission=m_a),
        state=st_a,
        mission=m_a,
        gate=rt_a.gate,
        tool_ctx=rt_a.ctx,
        executor_card=app.agents.cards()[0],
    )
    assert set(tr_a.formation_plan.selected_agents) == {
        "agent.mission_reasoning",
        "agent.orbit_analysis",
        "agent.power_analysis",
    }
    ok_a, issues_a = validate_capability_coverage(
        plan=tr_a.formation_plan, requirement=tr_a.requirements, registry=reg, budget=ResourceBudget()
    )
    assert ok_a and not issues_a

    # G: Unknown incident -> activates FaultDiagnosis + Telemetry + SafetyReview
    st_g = _state()
    m_g = _mission()
    rt_g = app.build_runtime(mission_id=m_g.mission_id, persist=False)
    tr_g, _ = orch.run(
        context=ContextAssembler().assemble(
            state=st_g,
            mission=m_g,
            incidents=[{"incident_id": "inc-unknown", "severity": "HIGH"}],
        ),
        state=st_g,
        mission=m_g,
        gate=rt_g.gate,
        tool_ctx=rt_g.ctx,
        executor_card=app.agents.cards()[0],
    )
    assert "agent.fault_diagnosis" in tr_g.formation_plan.selected_agents
    assert "agent.safety_review" in tr_g.formation_plan.selected_agents

    # H: Insufficient capabilities -> disabled registry refuses formation cleanly
    disabled_defs = tuple(d.model_copy(update={"enabled": False}) for d in reg.all())
    orch_dis = MultiAgentOrchestrator(
        tool_registry=app.registry,
        agent_registry=ControlledAgentRegistry(disabled_defs),
    )
    tr_h, prop_h = orch_dis.run(
        context=ContextAssembler().assemble(state=st_a, mission=m_a),
        state=st_a,
        mission=m_a,
        gate=rt_a.gate,
        tool_ctx=rt_a.ctx,
    )
    assert tr_h.formation_plan.refused is True
    assert tr_h.team_result.status == "REFUSED"
    assert prop_h.proposed_actions == []


def test_task_graph_unsupported_task_type_and_missing_dep() -> None:
    reg = ControlledAgentRegistry()
    bad_type = TaskDefinition(
        task_id="t1",
        objective="Bad",
        task_type="unsupported_type",
        assigned_agent_id="agent.power_analysis",
        required_capability="power_analysis",
    )
    with pytest.raises(TaskGraphValidationError, match="does not support task_type"):
        TaskDependencyGraph([bad_type], registry=reg)

    missing_dep = TaskDefinition(
        task_id="t2",
        objective="Missing",
        task_type="power_check",
        assigned_agent_id="agent.power_analysis",
        required_capability="power_analysis",
        dependencies=["does_not_exist"],
    )
    with pytest.raises(TaskGraphValidationError, match="missing task"):
        TaskDependencyGraph([missing_dep], registry=reg)


@pytest.mark.parametrize(
    "budget",
    [
        ResourceBudget(max_model_calls=1),
        ResourceBudget(max_tool_calls=1),
        ResourceBudget(max_tokens=1500),
        ResourceBudget(max_compute_cost=1.5),
    ],
)
def test_runtime_resource_budget_exhaustion_stops_safely(budget: ResourceBudget) -> None:
    app = build_application()
    state = _state(battery_soc=0.20, thermal_status=ThermalStatus.CRITICAL)
    mission = _mission()
    ctx = ContextAssembler().assemble(
        state=state,
        mission=mission,
        anomalies=[{"anomaly_id": "a1", "metric": "multi"}],
    )
    rt = app.build_runtime(mission_id=mission.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)

    trace, prop = orch.run(
        context=ctx,
        state=state,
        mission=mission,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        budget=budget,
        strategy=TeamFormationStrategy.RESOURCE_CONSTRAINED,
    )
    assert trace.team_result.status in {"INCOMPLETE", "REFUSED", "COMPLETED"}
    if trace.team_result.resource_usage.exhausted:
        assert trace.team_result.status == "INCOMPLETE"
        assert prop.proposed_actions == []


def test_concurrent_orchestration_runs_are_isolated() -> None:
    app = build_application()

    def _run_one(idx: int) -> tuple[str, int]:
        st = _state(battery_soc=0.85 if idx % 2 == 0 else 0.20)
        m = _mission()
        ctx = ContextAssembler().assemble(state=st, mission=m)
        rt = app.build_runtime(mission_id=m.mission_id, persist=False)
        orch = MultiAgentOrchestrator(tool_registry=app.registry)
        tr, _ = orch.run(
            context=ctx,
            state=st,
            mission=m,
            gate=rt.gate,
            tool_ctx=rt.ctx,
            executor_card=app.agents.cards()[0],
        )
        return tr.team_result.status, len(tr.formation_plan.selected_agents)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_run_one, range(8)))
    assert all(status == "COMPLETED" for status, _ in outcomes)


def test_specialist_exception_propagates_dependency_skip_cleanly(monkeypatch) -> None:
    app = build_application()
    state = _state()
    mission = _mission()
    ctx = ContextAssembler().assemble(state=state, mission=mission)
    rt = app.build_runtime(mission_id=mission.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)

    orig_run_task = orch._specialists.run_task

    def _boom(*, agent_def, task, **kwargs):
        if agent_def.agent_id == "agent.orbit_analysis":
            raise RuntimeError("simulated specialist crash")
        return orig_run_task(agent_def=agent_def, task=task, **kwargs)

    monkeypatch.setattr(orch._specialists, "run_task", _boom)

    trace, prop = orch.run(
        context=ctx,
        state=state,
        mission=mission,
        gate=rt.gate,
        tool_ctx=rt.ctx,
    )
    assert trace.team_result.status == "INCOMPLETE"
    statuses = {r.assigned_agent_id: r.status for r in trace.task_records}
    assert statuses["agent.orbit_analysis"] == TaskStatus.FAILED
    assert statuses["agent.mission_reasoning"] == TaskStatus.SKIPPED_DEPENDENCY_FAILED
    assert prop.proposed_actions == []


def test_durable_orchestration_persistence_across_store_reset(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "phase51.db"
    monkeypatch.setenv("ORBITX_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ORBITX_ENV", "test")
    get_settings.cache_clear()
    reset_engine()
    reset_application()

    app = create_app()
    with TestClient(app) as client:
        factory = get_session_factory(get_application().settings)
        with factory() as session:
            session.add(
                orm.OperatorRow(
                    operator_id="op-51",
                    username="op51",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.OPERATOR.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                )
            )
            session.commit()

        tok = client.post("/auth/login", json={"username": "op51", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        hdr = {"Authorization": f"Bearer {tok}"}

        run_resp = client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=hdr)
        assert run_resp.status_code == 200
        run_id = run_resp.json()["trace"]["run_id"]

        # Clear in-memory OrchestrationStore to simulate backend restart
        from app.api.routers.orchestration import get_orchestration_store

        get_orchestration_store().runs.clear()

        # Run must still be restored from SQLAlchemy OrchestrationRunRow
        get_resp = client.get(f"/orchestration/runs/{run_id}", headers=hdr)
        assert get_resp.status_code == 200
        assert get_resp.json()["run_id"] == run_id
        assert len(client.get("/orchestration/runs", headers=hdr).json()) >= 1

    reset_application()
    reset_engine()
    get_settings.cache_clear()
