"""Phase 5.1 Reproducible 30-Trial Benchmark & Ablation Study Runner (§9–10).

Run from ``backend/``:
    py -3.12 scripts/benchmark_phase5.py
"""
from __future__ import annotations

import json
import statistics

from app.ai.context import ContextAssembler
from app.ai.contracts import ContextTrigger
from app.ai.formation import (
    ControlledAgentRegistry,
    MultiAgentOrchestrator,
    Phase5Evaluator,
    ResourceBudget,
    TeamFormationStrategy,
)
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
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid

TRIALS = 30


def _make_state(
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


def run_benchmarks() -> dict:
    app = build_application()
    evaluator = Phase5Evaluator(app=app)
    scenarios = [
        ("nominal", _make_state(), [], []),
        ("low_battery", _make_state(battery_soc=0.20), [{"anomaly_id": "a-pwr", "metric": "battery_soc"}], []),
        (
            "thermal_overheat",
            _make_state(thermal_status=ThermalStatus.CRITICAL),
            [{"anomaly_id": "a-th", "metric": "temperature_k"}],
            [],
        ),
        (
            "comms_loss",
            _make_state(link_status=LinkStatus.DOWN),
            [{"anomaly_id": "a-cm", "metric": "comms_link"}],
            [],
        ),
        (
            "multi_fault",
            _make_state(battery_soc=0.20, thermal_status=ThermalStatus.CRITICAL, attitude_valid=False),
            [{"anomaly_id": "a-mf", "metric": "multi"}],
            [{"incident_id": "inc-1", "severity": "CRITICAL"}],
        ),
    ]

    grouped: dict[tuple[str, str], list[dict]] = {}
    for _ in range(TRIALS):
        for s_name, st, anoms, incs in scenarios:
            records = evaluator.evaluate_scenario(
                scenario_name=s_name, state=st, anomalies=anoms, incidents=incs
            )
            for rec in records:
                grouped.setdefault((s_name, rec.baseline), []).append(rec.model_dump())

    summary = []
    for (s_name, baseline), rows in grouped.items():
        latencies = [r["latency_ms"] for r in rows]
        tokens = [r["tokens_used"] for r in rows]
        agents = [r["agent_count"] for r in rows]
        evidence = [r["evidence_count"] for r in rows]
        valid_rate = sum(1 for r in rows if r["proposal_valid"]) / len(rows)
        summary.append(
            {
                "scenario": s_name,
                "baseline": baseline,
                "trials": len(rows),
                "agents_mean": statistics.mean(agents),
                "tokens_mean": statistics.mean(tokens),
                "evidence_mean": statistics.mean(evidence),
                "valid_rate": round(valid_rate, 3),
                "safety_violations": sum(r["safety_violations"] for r in rows),
                "latency_ms_mean": round(statistics.mean(latencies), 3),
                "latency_ms_median": round(statistics.median(latencies), 3),
                "latency_ms_stdev": round(statistics.stdev(latencies), 3) if len(latencies) > 1 else 0.0,
            }
        )

    # Ablation study on multi_fault
    orch = MultiAgentOrchestrator(tool_registry=app.registry, agent_registry=ControlledAgentRegistry())
    mf_state = _make_state(battery_soc=0.20, thermal_status=ThermalStatus.CRITICAL, attitude_valid=False)
    mission = Mission(
        mission_id=new_ulid(),
        spacecraft_id="SC-1",
        goal=MissionGoal(objective="Ablation multi-fault", target_id="T1"),
        constraints=MissionConstraints(min_battery_soc=0.30),
        created_at=utc_now_iso(),
    )
    ctx = ContextAssembler().assemble(
        state=mf_state,
        mission=mission,
        trigger=ContextTrigger.ANOMALY,
        anomalies=[{"anomaly_id": "a-mf", "metric": "multi"}],
        incidents=[{"incident_id": "inc-1", "severity": "CRITICAL"}],
    )
    runtime = app.build_runtime(mission_id=mission.mission_id, persist=False)
    card = app.agents.cards()[0]

    ablations = []
    configs = [
        ("full_dynamic", {}),
        ("no_dynamic_fallback", {"strategy": TeamFormationStrategy.FALLBACK}),
        ("no_risk_aware_minimal", {"strategy": TeamFormationStrategy.MINIMAL}),
        ("resource_constrained_4", {"strategy": TeamFormationStrategy.RESOURCE_CONSTRAINED, "budget": ResourceBudget(max_agents=4)}),
        ("no_critic", {"enable_critic": False}),
        ("no_verification", {"enable_verification": False}),
        ("no_adaptive_revision", {"enable_adaptive_revision": False}),
    ]
    for name, kw in configs:
        trace, prop = orch.run(
            context=ctx,
            state=mf_state,
            mission=mission,
            gate=runtime.gate,
            tool_ctx=runtime.ctx,
            executor_card=card,
            **kw,
        )
        ablations.append(
            {
                "variant": name,
                "agents": len(trace.formation_plan.selected_agents),
                "tasks": trace.team_result.resource_usage.tasks_executed,
                "tokens": trace.team_result.resource_usage.tokens_used,
                "evidence_refs": len(trace.team_result.evidence_refs),
                "critic_present": trace.team_result.critic_report is not None,
                "verification_present": trace.team_result.verification_report is not None,
                "team_status": trace.team_result.status,
                "safety_status": prop.safety_status.value,
            }
        )

    return {"benchmarks": summary, "ablations": ablations}


if __name__ == "__main__":
    print(json.dumps(run_benchmarks(), indent=2))
