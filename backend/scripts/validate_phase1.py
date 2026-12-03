"""End-to-end Phase 1 validation harness (scenarios A-E).

Runs the five documented end-to-end validation scenarios through the real
application wiring and asserts the fail-closed safety contract of Phase 1:

    A  nominal observation       -> mission success, image captured
    B  low battery               -> battery-floor POLICY rejects before simulation
    C  simulation failure        -> rejected at the SIMULATION stage (fail-closed)
    D  verification failure      -> rejected at the VERIFICATION stage
    E  permission failure        -> rejected at the PERMISSION stage (fail-closed)

This is a validation script, not a test module: it exits non-zero if any
scenario fails, and prints a machine-readable PASS/FAIL summary. Run it from
``backend/`` with ``python scripts/validate_phase1.py``.

All simulation output used here is explicitly synthetic (see docs/RESEARCH.md).
"""
from __future__ import annotations

import sys
from pathlib import Path

# Allow direct invocation: ``python scripts/validate_phase1.py`` from ``backend/``.
# The script lives in ``backend/scripts``, so put ``backend/`` on ``sys.path`` so
# the ``app`` package resolves regardless of how the interpreter is launched.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application.container import Application, build_application
from app.application.experiment_runner import ExperimentRunner
from app.application.scenarios import nominal_observation_seed
from app.domain.action import ProposedAction
from app.domain.enums import (
    GateDecision,
    GateStage,
    MissionType,
    Priority,
    RiskClass,
    SimulationStatus,
)
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.domain.simulation import SimulationResult
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.safety.gate import ExecutionGate
from app.simulation.service import SimulationService

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))


def _proposal(
    tool_name: str,
    *,
    risk_class: RiskClass = RiskClass.STATE_CHANGING,
    parameters: dict | None = None,
    mission_id: str | None = None,
) -> ProposedAction:
    return ProposedAction(
        action_id=new_ulid(),
        mission_id=mission_id,
        spacecraft_id="SC-1",
        requesting_agent="agent.mission",
        tool_name=tool_name,
        parameters=parameters or {},
        risk_class=risk_class,
        timestamp=utc_now_iso(),
    )


class _FailedSimulation(SimulationService):
    """Fault-injected simulation gateway: always reports a failed prediction.

    Used to prove that the Execution Gate fails closed at the SIMULATION stage
    when the simulator itself fails (the same contract the real engine upholds
    when ``engine.predict`` returns ``SimulationStatus.FAILED``).
    """

    def simulate_action(self, initial_state, **_: object) -> SimulationResult:  # type: ignore[override]
        return SimulationResult(
            simulation_id=new_ulid(),
            status=SimulationStatus.FAILED,
            synthetic=True,
            error={"code": "MODEL_DIVERGED", "message": "integration diverged (injected)"},
        )


def main() -> int:
    app: Application = build_application()
    runner = ExperimentRunner(app)

    # --- A: nominal observation (full pipeline, end to end) --------------- #
    outcome_a = runner.run_scenario("nominal_observation")
    check("A nominal mission succeeds", outcome_a.mission_outcome.mission_success is True)
    check("A executes point-then-capture", outcome_a.mission_outcome.actions_executed >= 2)
    final_a = outcome_a.mission_outcome.final_state
    check("A captures an image", final_a is not None and final_a.payload.images_captured > 0)
    check(
        "A event trail ends with MISSION_COMPLETED",
        "MISSION_COMPLETED" in [e["type"] for e in outcome_a.run.events],
    )

    # --- B: low battery (policy rejects before simulation) ---------------- #
    outcome_b = runner.run_scenario("low_battery_observation")
    rejected_b = [
        go for go in outcome_b.mission_outcome.gate_outcomes if go.gate.decision == GateDecision.REJECTED
    ]
    check("B mission fails cleanly", outcome_b.mission_outcome.mission_success is False)
    check(
        "B rejected at POLICY stage",
        bool(rejected_b) and all(go.gate.rejected_stage == GateStage.POLICY for go in rejected_b),
    )
    check("B nothing executed", outcome_b.mission_outcome.actions_executed == 0)
    check("B simulator never invoked", outcome_b.run.simulation_runs == 0)
    check(
        "B audit trail records SAFETY_REJECTED",
        "SAFETY_REJECTED" in [e["type"] for e in outcome_b.run.events],
    )

    # --- C: simulation failure (fail-closed at SIMULATION) ---------------- #
    runtime_c = app.build_runtime(persist=False)
    gate_c = ExecutionGate(
        registry=app.registry,
        simulation=_FailedSimulation(registry=app.registry),
        settings=app.settings,
        bus=runtime_c.bus,
    )
    outcome_c = gate_c.evaluate_only(
        _proposal("point_spacecraft", parameters={"target_id": "T1"}),
        nominal_observation_seed().spacecraft,
        agent_card=app.agents.get("agent.mission").card,
    )
    check(
        "C rejected at SIMULATION stage",
        outcome_c.gate.decision == GateDecision.REJECTED
        and outcome_c.gate.rejected_stage == GateStage.SIMULATION,
        f"stage={outcome_c.gate.rejected_stage}",
    )
    check(
        "C nothing executed",
        outcome_c.execution is not None and outcome_c.execution.executed is False,
    )

    # --- D: verification failure (mission floor breached) ----------------- #
    runtime_d = app.build_runtime(persist=False)
    seed_d = nominal_observation_seed()
    state_d = seed_d.spacecraft
    mission_d = Mission(
        mission_id=new_ulid(),
        mission_type=MissionType(seed_d.mission_type),
        goal=MissionGoal(objective=seed_d.objective, target_id=seed_d.target_id),
        constraints=MissionConstraints(
            max_duration_s=600.0,
            # Floor above the predicted minimum (nominal soc 0.85) so the
            # independent verifier must reject the simulated prediction.
            min_battery_soc=0.90,
            require_target_visibility=True,
            max_actions=16,
        ),
        spacecraft_id=state_d.spacecraft_id,
        priority=Priority.HIGH,
        created_at=utc_now_iso(),
    )
    outcome_d = runtime_d.gate.evaluate_only(
        _proposal(
            "point_spacecraft",
            parameters={"target_id": "T1"},
            mission_id=mission_d.mission_id,
        ),
        state_d,
        agent_card=app.agents.get("agent.mission").card,
        mission=mission_d,
    )
    check(
        "D rejected at VERIFICATION stage",
        outcome_d.gate.decision == GateDecision.REJECTED
        and outcome_d.gate.rejected_stage == GateStage.VERIFICATION,
        f"stage={outcome_d.gate.rejected_stage} reason={outcome_d.gate.rejected_reason}",
    )
    check(
        "D nothing executed",
        outcome_d.execution is not None and outcome_d.execution.executed is False,
    )

    # --- E: permission failure (fail-closed without an agent card) -------- #
    runtime_e = app.build_runtime(persist=False)
    outcome_e = runtime_e.gate.evaluate_only(
        _proposal("get_spacecraft_state", risk_class=RiskClass.READ),
        nominal_observation_seed().spacecraft,
        agent_card=None,
    )
    check(
        "E rejected at PERMISSION stage (missing card)",
        outcome_e.gate.decision == GateDecision.REJECTED
        and outcome_e.gate.rejected_stage == GateStage.PERMISSION,
        f"stage={outcome_e.gate.rejected_stage}",
    )
    # Disallowed tool with a real card: the orbit agent may not change state.
    outcome_e2 = runtime_e.gate.evaluate_only(
        _proposal("point_spacecraft", parameters={"target_id": "T1"}),
        nominal_observation_seed().spacecraft,
        agent_card=app.agents.get("agent.orbit").card,
    )
    check(
        "E rejected at PERMISSION stage (tool not permitted)",
        outcome_e2.gate.decision == GateDecision.REJECTED
        and outcome_e2.gate.rejected_stage == GateStage.PERMISSION,
        f"stage={outcome_e2.gate.rejected_stage}",
    )

    # --- summary ----------------------------------------------------------- #
    failed = [name for name, ok, _ in RESULTS if not ok]
    print()
    print(f"scenarios: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    print("PHASE 1 END-TO-END VALIDATION: ALL SCENARIOS A-E PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
