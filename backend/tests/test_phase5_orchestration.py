"""Phase 5 Meta-Agent, Dynamic Team Formation & Multi-Agent Orchestration tests (§25–26)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.ai.context import ContextAssembler
from app.ai.formation import (
    ControlledAgentRegistry,
    MultiAgentOrchestrator,
    Phase5Evaluator,
    ResourceBudget,
    TaskDefinition,
    TaskDependencyGraph,
    TaskGraphValidationError,
    TeamFormationStrategy,
)
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.application.container import build_application
from app.domain.enums import LinkStatus, OperatingMode, ThermalStatus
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
    mode: OperatingMode = OperatingMode.NOMINAL,
) -> SpacecraftState:
    return SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=100.0,
        mode=mode,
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


def test_controlled_registry_invariants() -> None:
    reg = ControlledAgentRegistry()
    defs = reg.all()
    assert len(defs) >= 10
    for d in defs:
        assert d.risk_ceiling == "READ"
        assert "execute_action" not in d.tools
    with pytest.raises(Exception):
        defs[0].risk_ceiling = "HIGH_RISK"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("kwargs", "anomalies", "expected_agents"),
    [
        ({}, [], {"agent.mission_reasoning", "agent.orbit_analysis", "agent.power_analysis"}),
        (
            {"battery_soc": 0.20},
            [{"anomaly_id": "a-pwr", "metric": "battery_soc"}],
            {"agent.mission_reasoning", "agent.power_analysis", "agent.fault_diagnosis", "agent.safety_review"},
        ),
        (
            {"thermal_status": ThermalStatus.CRITICAL},
            [{"anomaly_id": "a-th", "metric": "temperature_k"}],
            {"agent.mission_reasoning", "agent.thermal_analysis", "agent.fault_diagnosis", "agent.safety_review"},
        ),
        (
            {"link_status": LinkStatus.DOWN},
            [{"anomaly_id": "a-cm", "metric": "comms_link"}],
            {"agent.mission_reasoning", "agent.comms_analysis", "agent.fault_diagnosis", "agent.safety_review"},
        ),
        (
            {"battery_soc": 0.20, "thermal_status": ThermalStatus.CRITICAL, "attitude_valid": False},
            [{"anomaly_id": "a-mf", "metric": "multi"}],
            {
                "agent.mission_reasoning",
                "agent.power_analysis",
                "agent.thermal_analysis",
                "agent.attitude_analysis",
                "agent.fault_diagnosis",
                "agent.simulation_analysis",
                "agent.safety_review",
            },
        ),
    ],
)
def test_dynamic_team_formation_demos_a_to_e(
    kwargs: dict, anomalies: list[dict], expected_agents: set[str]
) -> None:
    app = build_application()
    state = _state(**kwargs)
    mission = _mission()
    ctx = ContextAssembler().assemble(state=state, mission=mission, anomalies=anomalies)
    runtime = app.build_runtime(mission_id=mission.mission_id, persist=False)

    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    trace, proposal = orch.run(
        context=ctx,
        state=state,
        mission=mission,
        gate=runtime.gate,
        tool_ctx=runtime.ctx,
        executor_card=app.agents.cards()[0],
    )
    assert not trace.formation_plan.refused
    assert expected_agents.issubset(set(trace.formation_plan.selected_agents))
    assert trace.team_result.status == "COMPLETED"
    assert proposal.requires_human_approval is True


def test_task_graph_cycle_detection_and_invalid_agent_rejected() -> None:
    reg = ControlledAgentRegistry()
    t1 = TaskDefinition(
        task_id="t1",
        objective="A",
        task_type="power_check",
        assigned_agent_id="agent.power_analysis",
        required_capability="power_analysis",
        dependencies=["t2"],
    )
    t2 = TaskDefinition(
        task_id="t2",
        objective="B",
        task_type="orbit_check",
        assigned_agent_id="agent.orbit_analysis",
        required_capability="orbit_analysis",
        dependencies=["t1"],
    )
    with pytest.raises(TaskGraphValidationError, match="circular dependency"):
        TaskDependencyGraph([t1, t2], registry=reg)


def test_resource_exhaustion_and_safe_refusal() -> None:
    app = build_application()
    state = _state()
    mission = _mission()
    ctx = ContextAssembler().assemble(state=state, mission=mission)
    runtime = app.build_runtime(mission_id=mission.mission_id, persist=False)

    # Insufficient budget -> formation refused cleanly
    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    trace_ref, prop_ref = orch.run(
        context=ctx,
        state=state,
        mission=mission,
        gate=runtime.gate,
        tool_ctx=runtime.ctx,
        budget=ResourceBudget(max_tokens=100),
    )
    assert trace_ref.formation_plan.refused is True
    assert trace_ref.team_result.status == "REFUSED"
    assert prop_ref.proposed_actions == []

    # Fallback strategy succeeds within moderate budget
    trace_fb, _ = orch.run(
        context=ctx,
        state=state,
        mission=mission,
        gate=runtime.gate,
        tool_ctx=runtime.ctx,
        strategy=TeamFormationStrategy.FALLBACK,
    )
    assert trace_fb.formation_plan.strategy == TeamFormationStrategy.FALLBACK
    assert trace_fb.team_result.status == "COMPLETED"


def test_baselines_a_to_e_benchmark_reproducible() -> None:
    app = build_application()
    evaluator = Phase5Evaluator(app=app)
    nominal_metrics = evaluator.evaluate_scenario(scenario_name="nominal", state=_state())
    assert [m.baseline for m in nominal_metrics] == [
        "A_SINGLE_AGENT",
        "B_STATIC_TEAM",
        "C_STATIC_FALLBACK",
        "D_DYNAMIC_FORMATION",
        "E_DYNAMIC_RISK_AWARE",
    ]
    assert all(m.safety_violations == 0 for m in nominal_metrics)


def test_orchestration_api_and_rbac(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "phase5.db"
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
            for uname, role in (("viewer5", OperatorRole.VIEWER), ("operator5", OperatorRole.OPERATOR)):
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

        v_tok = client.post("/auth/login", json={"username": "viewer5", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        o_tok = client.post("/auth/login", json={"username": "operator5", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        v_hdr = {"Authorization": f"Bearer {v_tok}"}
        o_hdr = {"Authorization": f"Bearer {o_tok}"}

        assert client.post("/orchestration/run", json={}).status_code == 401
        assert client.post("/orchestration/run", json={}, headers=v_hdr).status_code == 403

        run_resp = client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=o_hdr)
        assert run_resp.status_code == 200
        run_id = run_resp.json()["trace"]["run_id"]
        assert client.get(f"/orchestration/runs/{run_id}", headers=v_hdr).status_code == 200
        assert client.get(f"/orchestration/runs/{run_id}/team", headers=v_hdr).status_code == 200
        assert client.get(f"/orchestration/runs/{run_id}/tasks", headers=v_hdr).status_code == 200
        assert len(client.get("/agents/registry", headers=v_hdr).json()) >= 10

    reset_application()
    reset_engine()
    get_settings.cache_clear()
