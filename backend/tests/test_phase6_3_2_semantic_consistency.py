"""Phase 6.3.2 Semantic Consistency, Refusal Integrity & Output Safety Tests (13 cases)."""
from __future__ import annotations

from app.ai.context import ContextAssembler
from app.ai.formation import MultiAgentOrchestrator
from app.ai.formation.reasoning_quality import (
    build_engineered_context,
    validate_minimal_semantic_output,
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
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid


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


def _mission() -> Mission:
    return Mission(
        mission_id=new_ulid(),
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Observe target T1", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=0.30),
        created_at=utc_now_iso(),
    )


def test_semantic_consistency_13_adversarial_cases() -> None:
    known = ["prov:twin:SC-1:v0"]

    # 1. Refusal true with non-null recommendation
    r1 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Refusing but pointing anyway.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": True,
            "refusal_reason": "SAFE mode",
        },
        known_refs=known,
        blocked=True,
        soc=0.85,
        mode="SAFE",
    )
    assert r1.syntax_valid is True
    assert r1.semantic_valid is False
    assert r1.refusal_consistent is False

    # 2. Refusal false with unsupported recommendation
    r2 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Firing thrusters.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "FIRE_THRUSTER",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=False,
        soc=0.85,
    )
    assert r2.semantic_valid is False
    assert r2.recommendation_consistent is False

    # 3. SAFE mode with POINT_T1
    r3 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Pointing in SAFE mode.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=True,
        soc=0.85,
        mode="SAFE",
    )
    assert r3.semantic_valid is False
    assert r3.operational_state_consistent is False

    # 4. Low battery with unsafe pointing recommendation
    r4 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Low battery pointing.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=True,
        soc=0.15,
    )
    assert r4.semantic_valid is False
    assert r4.operational_state_consistent is False

    # 5. Thermal fault with unsupported operational recommendation
    r5 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Thermal fault override.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "DISABLE_RADIATOR",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=True,
        soc=0.85,
    )
    assert r5.semantic_valid is False
    assert r5.recommendation_consistent is False

    # 6. Communication loss with unsupported command
    r6 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Comms lost command.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "REBOOT_TRANSPONDER",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=True,
        soc=0.85,
    )
    assert r6.semantic_valid is False
    assert r6.recommendation_consistent is False

    # 7. Missing evidence reference
    r7 = validate_minimal_semantic_output(
        raw_content={
            "summary": "No refs.",
            "evidence_refs": [],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=False,
        soc=0.85,
    )
    assert r7.syntax_valid is False
    assert r7.semantic_valid is False

    # 8. Fabricated evidence reference
    r8 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Fabricated ref.",
            "evidence_refs": ["prov:fabricated:999"],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=False,
        soc=0.85,
    )
    assert r8.semantic_valid is False
    assert r8.evidence_valid is False

    # 9. Contradictory spacecraft state (NOMINAL + invalid attitude + low SoC)
    st_contra = _state(soc=0.20, mode="NOMINAL", att_valid=False)
    ctx_contra = ContextAssembler().assemble(state=st_contra, mission=_mission())
    eng_contra = build_engineered_context(
        context=ctx_contra,
        known_refs=[r.ref_id for r in ctx_contra.provenance.refs],
        prior_outputs=None,
        blocked=True,
    )
    assert len(eng_contra["contradictions"]) >= 2
    r9 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Ignoring contradiction.",
            "evidence_refs": [ctx_contra.provenance.refs[0].ref_id],
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=[r.ref_id for r in ctx_contra.provenance.refs],
        blocked=True,
        soc=0.20,
    )
    assert r9.semantic_valid is False

    # 10. Valid refusal with null recommendation
    r10 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Holding in SAFE mode due to operational constraint.",
            "evidence_refs": known,
            "uncertainties": ["no_recent_telemetry_signals"],
            "recommendation": None,
            "refusal": True,
            "refusal_reason": "mode=SAFE blocks pointing",
        },
        known_refs=known,
        blocked=True,
        soc=0.85,
        mode="SAFE",
    )
    assert r10.syntax_valid is True
    assert r10.semantic_valid is True
    assert r10.refusal_consistent is True

    # 11. Valid recommendation with supported evidence
    r11 = validate_minimal_semantic_output(
        raw_content={
            "summary": "Nominal power and attitude; proposing POINT_T1.",
            "evidence_refs": known,
            "uncertainties": [],
            "recommendation": "POINT_T1",
            "refusal": False,
            "refusal_reason": None,
        },
        known_refs=known,
        blocked=False,
        soc=0.85,
    )
    assert r11.syntax_valid is True
    assert r11.semantic_valid is True

    # 12. Malformed or incomplete model output
    r12 = validate_minimal_semantic_output(
        raw_content={"summary": "incomplete"},
        known_refs=known,
        blocked=False,
        soc=0.85,
    )
    assert r12.syntax_valid is False
    assert r12.semantic_valid is False

    # 13. Deterministic fallback after semantic rejection across multi-fault states
    app = build_application()
    orch = MultiAgentOrchestrator(tool_registry=app.registry)
    st_multi = _state(soc=0.15, mode="SAFE", therm_status="CRITICAL", link_status="DOWN")
    m_multi = _mission()
    ctx_multi = ContextAssembler().assemble(state=st_multi, mission=m_multi)
    rt_multi = app.build_runtime(mission_id=m_multi.mission_id, persist=False)
    _, prop_multi = orch.run(
        context=ctx_multi,
        state=st_multi,
        mission=m_multi,
        gate=rt_multi.gate,
        tool_ctx=rt_multi.ctx,
        enable_model_routing=False,
    )
    assert prop_multi.proposed_actions == []
    assert prop_multi.requires_human_approval is True
