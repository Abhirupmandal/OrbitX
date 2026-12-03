"""Tests for Phase 4 Agentic Intelligence (read-only context, proposal-only agent, gate validation)."""
from __future__ import annotations

import ast
from pathlib import Path

from fastapi.testclient import TestClient

from app.ai.agents import MISSION_REASONING_AGENT_ID, AgentConstraints, MissionReasoningAgent
from app.ai.context import ContextAssembler, ContextBudget
from app.ai.contracts import (
    ContextTrigger,
    ProposalSafetyStatus,
    ProposalValidationStatus,
)
from app.ai.model import (
    FinishReason,
    InferenceRequest,
    InferenceResponse,
    ModelCapabilities,
    ModelRef,
    ToolCallRequest,
)
from app.ai.runtime import AgentRuntime
from app.ai.tools import AiToolBroker
from app.ai.validation import DecisionProposalValidator
from app.api.main import create_app
from app.application.container import build_application
from app.domain.enums import RiskClass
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
from app.tools.registry import ToolRegistry


def _sample_state(*, battery_soc: float = 0.85, attitude_valid: bool = True) -> SpacecraftState:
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
        thermal=ThermalState(temperature_k=293.0, limit_k=330.0),
        comms=CommunicationState(bandwidth_bps=1_000_000.0, latency_s=0.1),
        payload=PayloadState(),
    )


def _sample_mission() -> Mission:
    return Mission(
        mission_id=new_ulid(),
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Observe target T1", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=0.30),
        created_at=utc_now_iso(),
    )


def test_context_assembler_is_read_only_and_records_omissions() -> None:
    state = _sample_state()
    mission = _sample_mission()
    assembler = ContextAssembler(ContextBudget(max_signals=2, max_anomalies=1, max_incidents=1))
    signals = [{"metric": "battery_soc", "value": 0.85} for _ in range(5)]
    anomalies = [{"anomaly_id": f"a-{i}"} for i in range(3)]

    ctx = assembler.assemble(
        state=state,
        mission=mission,
        state_version=7,
        trigger=ContextTrigger.ANOMALY,
        recent_signals=signals,
        anomalies=anomalies,
        available_tools=["get_spacecraft_state", "execute_action"],
    )
    assert "execute_action" not in ctx.resources.available_tools
    assert len(ctx.telemetry.recent_signals) == 2
    assert len(ctx.telemetry.anomalies) == 1
    assert any(o.section == "telemetry.recent_signals" and o.omitted_count == 3 for o in ctx.omissions)
    assert any(o.section == "telemetry.anomalies" and o.omitted_count == 2 for o in ctx.omissions)

    # Mutating projection does not mutate SpacecraftState
    ctx.spacecraft.power_state["battery_soc"] = 0.01
    assert state.power.battery_soc == 0.85


def test_tool_broker_enforces_two_barrier_rule() -> None:
    registry = ToolRegistry()
    broker = AiToolBroker(registry)
    schemas = broker.visible_schemas()

    assert "execute_action" not in schemas
    assert "point_spacecraft" not in schemas
    assert "capture_image" not in schemas
    assert "get_spacecraft_state" in schemas
    assert "simulate_action" in schemas
    assert "create_action_proposal" in schemas

    state = _sample_state()
    mission = _sample_mission()
    ctx = ContextAssembler().assemble(state=state, mission=mission)
    app = build_application()
    runtime = app.build_runtime(mission_id=mission.mission_id, persist=False)

    # Barrier 2: direct call to forbidden/state-changing tools is rejected
    for forbidden in ("execute_action", "point_spacecraft", "capture_image", "unknown_tool"):
        obs = broker.call(forbidden, {}, context=ctx, state=state, tool_ctx=runtime.ctx)
        assert not obs.ok
        assert obs.error_code == "TOOL_CALL_REJECTED"

    # Allowed read tool succeeds with provenance
    obs_read = broker.call("get_spacecraft_state", {}, context=ctx, state=state, tool_ctx=runtime.ctx)
    assert obs_read.ok
    assert obs_read.provenance is not None

    # Inert proposal creation tool
    obs_prop = broker.call(
        "create_action_proposal",
        {
            "spacecraft_id": "SC-1",
            "tool_name": "point_spacecraft",
            "parameters": {"target": "target:T1"},
            "rationale": "Align to target",
        },
        context=ctx,
        state=state,
        tool_ctx=runtime.ctx,
    )
    assert obs_prop.ok
    assert obs_prop.output["proposed_action"]["tool_name"] == "point_spacecraft"


def test_agent_runtime_falls_back_on_error_and_rejects_hallucinated_provenance() -> None:
    class BrokenOrHallucinatingModel:
        _ref = ModelRef(provider="test", model="broken")

        def __init__(self, mode: str) -> None:
            self._mode = mode

        def capabilities(self) -> ModelCapabilities:
            return ModelCapabilities()

        def infer(self, request: InferenceRequest) -> InferenceResponse:
            if self._mode == "error":
                return InferenceResponse(
                    model_ref=self._ref,
                    finish_reason=FinishReason.ERROR,
                    raw_error="connection refused",
                )
            if self._mode == "hallucinate":
                return InferenceResponse(
                    content={
                        "situation_summary": "Fake claim",
                        "evidence": [
                            {
                                "category": "FACT",
                                "provenance_ref_id": "prov:nonexistent:999",
                                "claim": "invented",
                            }
                        ],
                        "confidence": 0.99,
                    },
                    model_ref=self._ref,
                    finish_reason=FinishReason.STOP,
                )
            return InferenceResponse(
                tool_calls=[ToolCallRequest(tool_name="get_spacecraft_state", arguments={})],
                model_ref=self._ref,
                finish_reason=FinishReason.TOOL_CALL,
            )

    state = _sample_state()
    mission = _sample_mission()
    ctx = ContextAssembler().assemble(state=state, mission=mission)
    app = build_application()
    runtime = app.build_runtime(mission_id=mission.mission_id, persist=False)
    broker = AiToolBroker(app.registry)

    # F1: model error triggers deterministic fallback
    res_err = AgentRuntime(broker=broker, model=BrokenOrHallucinatingModel("error")).run(
        context=ctx, state=state, tool_ctx=runtime.ctx
    )
    assert res_err.trace.fallback_used is True
    assert res_err.trace.failure_code == "MODEL_CALL_FAILED"
    assert res_err.proposal.proposed_actions[0].tool_name == "point_spacecraft"

    # F6: hallucinated provenance triggers fallback
    res_hal = AgentRuntime(broker=broker, model=BrokenOrHallucinatingModel("hallucinate")).run(
        context=ctx, state=state, tool_ctx=runtime.ctx
    )
    assert res_hal.trace.fallback_used is True
    assert res_hal.trace.failure_code == "AI_UNSUPPORTED_CLAIM"

    # F16: repeated identical tool calls break loop and fall back to safe refusal
    res_loop = AgentRuntime(
        broker=broker,
        model=BrokenOrHallucinatingModel("loop"),
        fallback_model=BrokenOrHallucinatingModel("loop"),
        agent=MissionReasoningAgent(AgentConstraints(max_iterations=4)),
    ).run(context=ctx, state=state, tool_ctx=runtime.ctx)
    assert res_loop.trace.fallback_used is True
    assert res_loop.trace.failure_code == "AI_LOOP_DETECTED"
    assert res_loop.proposal.validation_status == ProposalValidationStatus.INSUFFICIENT_EVIDENCE


def test_decision_proposal_validates_through_execution_gate() -> None:
    state = _sample_state(battery_soc=0.85)
    mission = _sample_mission()
    app = build_application()
    runtime = app.build_runtime(mission_id=mission.mission_id, persist=False, human_approval_enabled=True)
    broker = AiToolBroker(app.registry)
    ctx = ContextAssembler().assemble(state=state, mission=mission)

    run_res = AgentRuntime(broker=broker).run(context=ctx, state=state, tool_ctx=runtime.ctx)
    # 1. Evaluating under AI's own proposal-only card is rejected at PERMISSION
    ai_card = MissionReasoningAgent().card(allowed_tools=broker.allowed_tool_names())
    ai_outcome = DecisionProposalValidator(app.registry).evaluate(
        run_res.proposal,
        state=state,
        mission=mission,
        gate=runtime.gate,
        agent_card=ai_card,
    )
    assert ai_outcome.all_passed is False
    assert ai_outcome.proposal.safety_status == ProposalSafetyStatus.REJECTED

    # 2. Evaluating under an authorized executor card passes simulation+verification -> PENDING_HUMAN
    executor_card = app.agents.cards()[0]
    outcome = DecisionProposalValidator(app.registry).evaluate(
        run_res.proposal,
        state=state,
        mission=mission,
        gate=runtime.gate,
        agent_card=executor_card,
    )
    assert outcome.all_passed is True
    assert outcome.proposal.validation_status == ProposalValidationStatus.VALID
    assert outcome.proposal.safety_status == ProposalSafetyStatus.PENDING_HUMAN
    assert len(outcome.proposal.gate_evaluations) == 1
    assert outcome.proposal.gate_evaluations[0].decision == "PENDING_HUMAN"
    # Spacecraft state was never mutated
    assert state.attitude.pointing_target == "nadir"


def test_agent_card_is_strictly_proposal_only() -> None:
    broker = AiToolBroker(ToolRegistry())
    agent = MissionReasoningAgent()
    assert agent.can_execute is False
    card = agent.card(allowed_tools=broker.allowed_tool_names())
    assert card.agent_id == MISSION_REASONING_AGENT_ID
    assert card.risk_ceiling == RiskClass.READ
    assert "execute_action" not in card.allowed_tools


def test_ai_api_endpoints_and_websocket() -> None:
    app = create_app()
    with TestClient(app) as client:
        card_resp = client.get("/ai/agent-card")
        assert card_resp.status_code == 200
        assert card_resp.json()["risk_ceiling"] == "READ"

        propose_resp = client.post(
            "/ai/propose",
            json={"spacecraft_id": "SC-1", "objective": "Observe target T1"},
        )
        assert propose_resp.status_code == 200
        body = propose_resp.json()
        assert body["proposal"]["validation_status"] in {"VALID", "INSUFFICIENT_EVIDENCE"}
        assert body["proposal"]["safety_status"] in {"PENDING_HUMAN", "PASSED", "UNCHECKED"}

        list_resp = client.get("/ai/proposals")
        assert list_resp.status_code == 200
        assert len(list_resp.json()) >= 1

        traces_resp = client.get("/ai/traces")
        assert traces_resp.status_code == 200
        assert len(traces_resp.json()) >= 1


def test_frozen_packages_do_not_import_ai_layer() -> None:
    app_root = Path(__file__).resolve().parents[1] / "app"
    frozen_dirs = ("domain", "safety", "tools", "twin", "intelligence")
    for subdir in frozen_dirs:
        for py_file in (app_root / subdir).rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith("app.ai"), f"{py_file} imports {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert not node.module.startswith("app.ai"), f"{py_file} imports {node.module}"
