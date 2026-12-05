"""Phase 6 Adaptive Model Intelligence, Routing, Dataset & Experiment tests."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.ai.model import ChatMessage, InferenceRequest
from app.ai.routing import (
    AdaptiveModelRouter,
    DatasetPipeline,
    HardwareBudget,
    LlamaCppModelAdapter,
    LoRAExperimentConfig,
    MockModelProvider,
    ModelAvailability,
    ModelInferenceTrace,
    ModelRegistry,
    Phase6Evaluator,
    QLoRAExperimentConfig,
    QuantizationExperimentConfig,
    RoutingRequest,
    RoutingStrategy,
    TrainingExample,
    check_lora_qlora_feasibility,
    run_quantization_comparison,
)
from app.api.dependencies import get_application, reset_application
from app.api.main import create_app
from app.platform import orm
from app.platform.config import get_settings
from app.platform.db import get_session_factory, reset_engine
from app.platform.events import utc_now_iso
from app.security.auth import OperatorRole, hash_password


def test_model_registry_and_router_strategies() -> None:
    reg = ModelRegistry()
    # Mark local quantized models READY to test routing selection
    reg.set_availability("qwen2.5:1.5b-q4", ModelAvailability.READY)
    reg.set_availability("qwen2.5:3b-q4", ModelAvailability.READY)

    router = AdaptiveModelRouter(reg)

    # QUALITY_FIRST picks largest fitting model (qwen2.5:3b-q4 under 6GB VRAM)
    d_qual = router.route(
        RoutingRequest(
            agent_role="mission_synthesis",
            task_type="mission_synthesis",
            strategy=RoutingStrategy.QUALITY_FIRST,
            budget=HardwareBudget(max_vram_mb=6144),
        )
    )
    assert d_qual.selected_model_id == "qwen2.5:3b-q4"

    # RESOURCE_CONSTRAINED with 1600MB VRAM picks smaller qwen2.5:1.5b-q4 or mock
    d_res = router.route(
        RoutingRequest(
            agent_role="mission_synthesis",
            task_type="mission_synthesis",
            strategy=RoutingStrategy.RESOURCE_CONSTRAINED,
            budget=HardwareBudget(max_vram_mb=1600),
        )
    )
    assert d_res.estimated_vram_mb <= 1600

    # DETERMINISTIC_FALLBACK always picks deterministic baseline
    d_fb = router.route(
        RoutingRequest(
            agent_role="mission_synthesis",
            task_type="mission_synthesis",
            strategy=RoutingStrategy.DETERMINISTIC_FALLBACK,
        )
    )
    assert d_fb.selected_model_id == "orbitx-deterministic-baseline"
    assert d_fb.used_deterministic_fallback is True


def test_adapters_fail_closed_and_never_execute_code() -> None:
    mock_err = MockModelProvider(fail_with="simulated timeout")
    resp = mock_err.infer(InferenceRequest(messages=[ChatMessage(role="user", content="{}")]))
    assert resp.finish_reason.value == "ERROR"

    llama = LlamaCppModelAdapter()
    l_resp = llama.infer(InferenceRequest(messages=[ChatMessage(role="user", content="{}")]))
    assert l_resp.finish_reason.value == "ERROR"


def test_dataset_pipeline_dedup_secret_rejection_and_no_leakage() -> None:
    with pytest.raises(Exception):
        TrainingExample(
            example_id="ex-bad-secret",
            task_type="mission_synthesis",
            agent_role="mission_reasoning",
            input_context={"api_key": "sk-secret-12345"},
            evidence_refs=["prov:twin:SC-1:v0"],
            expected_structured_output={"summary": "ok"},
            synthetic_or_real="SYNTHETIC",
            source="unit_test",
        )

    examples = [
        TrainingExample(
            example_id=f"ex-{i}",
            task_type="mission_synthesis",
            agent_role="mission_reasoning",
            input_context={"soc": 0.5 + i * 0.05},
            evidence_refs=["prov:twin:SC-1:v0"],
            expected_structured_output={"summary": f"obs {i}"},
            synthetic_or_real="SYNTHETIC",
            source="unit_test",
        )
        for i in range(6)
    ]
    # Duplicate example 0
    examples.append(examples[0].model_copy(update={"example_id": "ex-dup"}))

    split = DatasetPipeline().prepare(examples)
    assert split.total_input == 7
    assert split.deduplicated_count == 6
    assert split.leakage_detected is False
    assert split.synthetic_count == 6
    assert len(split.train) + len(split.validation) + len(split.test) == 6


def test_quantization_lora_qlora_configs_and_baselines_a_to_h() -> None:
    q_cfg = QuantizationExperimentConfig(experiment_id="q-exp-1")
    assert "INT4" in q_cfg.formats
    rows = run_quantization_comparison()
    assert any(r["quantization"] == "INT4" and r["fits_vram_6gb"] for r in rows)

    lora = LoRAExperimentConfig(experiment_id="lora-1")
    qlora = QLoRAExperimentConfig(experiment_id="qlora-1")
    assert lora.rank_r == 8 and qlora.bnb_4bit_quant_type == "nf4"

    feas = check_lora_qlora_feasibility()
    assert isinstance(feas.lora_feasible, bool)

    traces = Phase6Evaluator().evaluate_all()
    assert len(traces) == 8
    assert all(isinstance(t, ModelInferenceTrace) for t in traces)


def test_models_api_rbac_and_trace_persistence(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "phase6.db"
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
                    operator_id="op-v6",
                    username="viewer6",
                    password_hash=hash_password("StrongPass123!"),
                    role=OperatorRole.VIEWER.value,
                    is_active=True,
                    created_at=utc_now_iso(),
                )
            )
            session.commit()

        assert client.get("/models").status_code == 401
        tok = client.post("/auth/login", json={"username": "viewer6", "password": "StrongPass123!"}).json()[
            "access_token"
        ]
        hdr = {"Authorization": f"Bearer {tok}"}

        assert client.get("/models", headers=hdr).status_code == 200
        status_resp = client.get("/models/status", headers=hdr)
        assert status_resp.status_code == 200
        assert "routing_preview" in status_resp.json()
        assert "feasibility" in status_resp.json()
        assert len(client.get("/models/traces", headers=hdr).json()) == 8

    reset_application()
    reset_engine()
    get_settings.cache_clear()


def test_meta_agent_model_assignment_and_failure_modes() -> None:
    from app.ai.context import ContextAssembler
    from app.ai.formation import MetaAgent
    from app.domain.mission import Mission, MissionGoal
    from app.domain.spacecraft import (
        AttitudeState,
        CommunicationState,
        OrbitState,
        PayloadState,
        PowerState,
        SpacecraftState,
        ThermalState,
    )

    st = SpacecraftState(
        spacecraft_id="SC-1",
        timestamp=utc_now_iso(),
        sim_time_s=0.0,
        orbit=OrbitState(altitude_m=550_000.0, inclination_rad=0.9, period_s=5700.0, phase_rad=0.0, epoch_s=0.0),
        attitude=AttitudeState(),
        power=PowerState(
            battery_soc=0.9,
            battery_capacity_wh=1000.0,
            battery_energy_wh=900.0,
            generation_w=120.0,
            consumption_w=60.0,
        ),
        thermal=ThermalState(temperature_k=293.0, limit_k=330.0),
        comms=CommunicationState(bandwidth_bps=1_000_000.0, latency_s=0.1),
        payload=PayloadState(),
    )
    m = Mission(mission_id="m-p6", spacecraft_id="SC-1", goal=MissionGoal(objective="Obs"), created_at=utc_now_iso())
    ctx = ContextAssembler().assemble(state=st, mission=m)
    meta = MetaAgent()
    req = meta.analyze_requirements(ctx)
    plan = meta.form_team(requirement=req, context=ctx)
    assignments = meta.assign_models(plan=plan, requirement=req)
    assert set(assignments.keys()) == set(plan.selected_agents)

    # Context overflow / VRAM exhaustion falls back cleanly to deterministic baseline
    router = AdaptiveModelRouter(ModelRegistry())
    ovf = router.route(
        RoutingRequest(
            agent_role="mission_synthesis",
            task_type="mission_synthesis",
            context_size=65536,
            budget=HardwareBudget(max_vram_mb=128, max_context_size=4096),
        )
    )
    assert ovf.used_deterministic_fallback is True
    assert ovf.selected_model_id == "orbitx-deterministic-baseline"
