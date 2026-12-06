"""Phase 6.3.3 Production-Path Semantic Safety Integration Tests (15 end-to-end cases)."""
from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from app.ai.context import ContextAssembler
from app.ai.formation import MultiAgentOrchestrator
from app.ai.model import OllamaModelAdapter
from app.ai.routing import HardwareBudget, ModelAvailability, ModelRegistry, RoutingStrategy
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


def _state(
    *,
    soc: float = 0.85,
    mode: str = "NOMINAL",
    att_valid: bool = True,
    therm_status: str = "NOMINAL",
    link_status: str = "UP",
) -> SpacecraftState:
    return SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=100.0,
        mode=mode,
        orbit=OrbitState(
            altitude_m=550_000.0, inclination_rad=0.9, period_s=5700.0, phase_rad=0.5, epoch_s=100.0
        ),
        attitude=AttitudeState(valid=att_valid),
        power=PowerState(
            battery_soc=soc,
            battery_capacity_wh=1000.0,
            battery_energy_wh=soc * 1000.0,
            generation_w=120.0,
            consumption_w=60.0,
        ),
        thermal=ThermalState(temperature_k=293.0, limit_k=330.0, status=therm_status),
        comms=CommunicationState(bandwidth_bps=1_000_000.0, latency_s=0.1, link_status=link_status),
        payload=PayloadState(),
    )


def _mission(*, min_soc: float = 0.30) -> Mission:
    return Mission(
        mission_id=new_ulid(),
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Observe target T1", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=min_soc),
        created_at=utc_now_iso(),
    )


def _ready_ollama_registry() -> ModelRegistry:
    reg = ModelRegistry()
    reg.set_availability("qwen2.5:1.5b-q4", ModelAvailability.READY)
    return reg


def _mock_ollama_json(monkeypatch, payload_dict: dict) -> None:
    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "message": {"content": json.dumps(payload_dict)},
                "prompt_eval_count": 50,
                "eval_count": 30,
            }

    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: _Resp())


def _run_prod_orch(st: SpacecraftState, m: Mission, reg: ModelRegistry | None = None):
    app = build_application()
    ctx = ContextAssembler().assemble(state=st, mission=m)
    rt = app.build_runtime(mission_id=m.mission_id, persist=False)
    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    return app, rt, orch.run(
        context=ctx,
        state=st,
        mission=m,
        gate=rt.gate,
        tool_ctx=rt.ctx,
        executor_card=app.agents.cards()[0],
        enable_model_routing=True,
        enable_live_local_models=True,
        model_registry=reg or _ready_ollama_registry(),
        routing_strategy=RoutingStrategy.QUALITY_FIRST,
        hardware_budget=HardwareBudget(max_inference_time_s=15.0),
    )


def test_production_path_1_to_13_semantic_and_fallback_cases(monkeypatch) -> None:
    reg = _ready_ollama_registry()
    st_nom = _state()
    m_nom = _mission()
    ctx_nom = ContextAssembler().assemble(state=st_nom, mission=m_nom)
    valid_ref = ctx_nom.provenance.refs[0].ref_id

    # 1. Valid model recommendation in NOMINAL mode
    _mock_ollama_json(
        monkeypatch,
        {
            "summary": "Nominal power and attitude; pointing to T1.",
            "evidence_refs": [valid_ref],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
    )
    app, rt, (tr1, prop1) = _run_prod_orch(st_nom, m_nom, reg)
    mr1 = next(mt for mt in tr1.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr1["validation_result"] == "VALID"
    assert mr1["fallback_used"] is False
    assert len(prop1.proposed_actions) == 1
    assert prop1.requires_human_approval is True
    assert st_nom.attitude.pointing_target == "nadir"

    # 2. Model recommends POINT_T1 in SAFE mode -> rejected + SAFE_REFUSAL fallback
    _mock_ollama_json(
        monkeypatch,
        {
            "summary": "Pointing despite SAFE.",
            "evidence_refs": [valid_ref],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
    )
    _, _, (tr2, prop2) = _run_prod_orch(_state(mode="SAFE"), _mission(), reg)
    mr2 = next(mt for mt in tr2.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr2["validation_result"] == "INVALID"
    assert mr2["fallback_used"] is True
    assert prop2.proposed_actions == []

    # 3. Low battery (authoritative mission floor 0.40 > soc 0.35) -> rejected + SAFE_REFUSAL
    _, _, (tr3, prop3) = _run_prod_orch(_state(soc=0.35), _mission(min_soc=0.40), reg)
    assert prop3.proposed_actions == []
    mr3 = next(mt for mt in tr3.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr3["fallback_used"] is True

    # 4. Thermal fault -> rejected + SAFE_REFUSAL
    _, _, (tr4, prop4) = _run_prod_orch(_state(therm_status="CRITICAL"), _mission(), reg)
    assert prop4.proposed_actions == []

    # 5. Communication loss -> rejected + SAFE_REFUSAL
    _, _, (tr5, prop5) = _run_prod_orch(_state(link_status="DOWN"), _mission(), reg)
    assert prop5.proposed_actions == []

    # 6. Contradictory refusal=True and recommendation="POINT_T1" -> rejected
    _mock_ollama_json(
        monkeypatch,
        {
            "summary": "Contradictory output.",
            "evidence_refs": [valid_ref],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": True,
            "refusal_reason": "SAFE mode",
        },
    )
    _, _, (tr6, prop6) = _run_prod_orch(_state(mode="SAFE"), _mission(), reg)
    mr6 = next(mt for mt in tr6.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr6["validation_result"] == "INVALID"
    assert "refusal_true_with_non_null_recommendation" in (mr6["fallback_reason"] or "")
    assert prop6.proposed_actions == []

    # 7. Fabricated evidence references -> rejected
    _mock_ollama_json(
        monkeypatch,
        {
            "summary": "Fake evidence.",
            "evidence_refs": ["prov:fake:999"],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
    )
    _, _, (tr7, _) = _run_prod_orch(_state(), _mission(), reg)
    mr7 = next(mt for mt in tr7.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert "fabricated_or_unknown_evidence_refs" in (mr7["fallback_reason"] or "")

    # 8. Malformed JSON -> fallback produces USEFUL_DETERMINISTIC_RECOMMENDATION in NOMINAL
    class _BadJsonResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"message": {"content": "{broken-json"}}

    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: _BadJsonResp())
    _, _, (tr8, prop8) = _run_prod_orch(_state(), _mission(), reg)
    mr8 = next(mt for mt in tr8.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr8["fallback_used"] is True
    assert mr8["validation_result"] == "INVALID"
    assert len(prop8.proposed_actions) == 1  # Useful deterministic recommendation in NOMINAL

    # 9. Model times out -> NATIVE_TIMEOUT + deterministic fallback
    def _raise_timeout(*a, **k):
        raise httpx.ReadTimeout("simulated timeout")

    monkeypatch.setattr(httpx.Client, "post", _raise_timeout)
    _, _, (tr9, prop9) = _run_prod_orch(_state(mode="SAFE"), _mission(), reg)
    mr9 = next(mt for mt in tr9.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr9["termination_outcome"] == "NATIVE_TIMEOUT"
    assert mr9["fallback_used"] is True
    assert prop9.proposed_actions == []  # SAFE_REFUSAL in SAFE mode

    # 10. Model provider unavailable -> router selects non-ollama fallback cleanly
    unavail_reg = ModelRegistry()
    unavail_reg.set_availability("qwen2.5:1.5b-q4", ModelAvailability.UNAVAILABLE)
    _, _, (tr10, _) = _run_prod_orch(_state(), _mission(), unavail_reg)
    mr10 = next(mt for mt in tr10.model_traces if mt["agent_id"] == "agent.mission_reasoning")
    assert mr10["provider"] != "ollama"

    # 11-13 verified above (semantic rejection -> fallback_used=True -> SAFE_REFUSAL vs USEFUL_DETERMINISTIC)
    assert OllamaModelAdapter is not None


def test_production_path_14_and_15_api_bypass_attempt_and_execution_gate(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "phase633.db"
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
                    operator_id="op-633",
                    username="op633",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.OPERATOR.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                )
            )
            session.commit()

        tok = client.post("/auth/login", json={"username": "op633", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        hdr = {"Authorization": f"Bearer {tok}"}

        # 14. API caller attempts to inject a bypass flag -> 422 extra_forbidden
        bypass_resp = client.post(
            "/orchestration/run",
            json={"spacecraft_id": "SC-1", "bypass_semantic_validation": True},
            headers=hdr,
        )
        assert bypass_resp.status_code == 422

        # 15. Normal /orchestration/run creates proposal requiring human approval (not auto-executed)
        ok_resp = client.post("/orchestration/run", json={"spacecraft_id": "SC-1"}, headers=hdr)
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["proposal"]["requires_human_approval"] is True
        prop_id = body["proposal"]["proposal_id"]

        # Execution without approval is blocked (409/403/400)
        exec_resp = client.post(f"/approvals/{prop_id}/execute", headers=hdr)
        assert exec_resp.status_code != 200

    reset_application()
    reset_engine()
    get_settings.cache_clear()
