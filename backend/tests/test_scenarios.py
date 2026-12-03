"""Tests for the deterministic scenarios and the experiment runner.

Each scenario is a full end-to-end pipeline: agents -> proposals -> Execution
Gate -> execution -> finalization. These tests assert the documented outcomes
(docs/ROADMAP.md M1, Phase 1 §16):

* ``nominal_observation``        -> mission success (point then capture)
* ``low_battery_observation``     -> battery-floor policy rejects, mission fails
* ``fault_recovery``              -> circuit breaker latched, mission in SAFE_HOLD

They also pin determinism (same seed -> same result) and persistence when a
session is supplied.
"""
from __future__ import annotations

import pytest

from app.application.experiment_runner import ExperimentRunner
from app.application.scenarios import scenario_names
from app.domain.enums import GateDecision, GateStage, MissionPhase, MissionStatus
from app.domain.experiment import ExperimentRun
from app.platform.errors import NotFoundError


@pytest.fixture()
def runner(app) -> ExperimentRunner:
    return ExperimentRunner(app)


# --------------------------------------------------------------------------- #
# Scenario registry
# --------------------------------------------------------------------------- #
def test_scenario_registry_has_expected_names() -> None:
    assert scenario_names() == ["fault_recovery", "low_battery_observation", "nominal_observation"]


def test_nominal_seed_parameters() -> None:
    from app.application.scenarios import nominal_observation_seed

    seed = nominal_observation_seed()
    assert seed.scenario_name == "nominal_observation"
    assert seed.target_id == "T1"
    assert seed.seed == 42
    assert seed.spacecraft.power.battery_soc == pytest.approx(0.85)


def test_unknown_scenario_raises_not_found(runner) -> None:
    with pytest.raises(NotFoundError):
        runner.run_scenario("no_such_scenario")


# --------------------------------------------------------------------------- #
# End-to-end outcomes
# --------------------------------------------------------------------------- #
def test_nominal_observation_mission_completes(runner) -> None:
    outcome = runner.run_scenario("nominal_observation")
    assert outcome.mission_outcome.mission_success is True
    assert outcome.run.mission_success is True
    assert outcome.run.mission_status == MissionStatus.COMPLETED.value
    assert outcome.mission.status == MissionStatus.COMPLETED
    assert outcome.mission.phase == MissionPhase.COMPLETED
    # Success requires an actual image capture, not pointing alone.
    assert outcome.mission_outcome.actions_executed >= 2
    final = outcome.mission_outcome.final_state
    assert final is not None and final.payload.images_captured > 0
    # The event trail must end in the completion event.
    types = [e["type"] for e in outcome.run.events]
    assert "MISSION_COMPLETED" in types


def test_low_battery_mission_fails_on_policy(runner) -> None:
    """The battery-floor POLICY rejects the action *before* simulation runs.

    In the frozen Execution Gate ordering, policy evaluation precedes the
    simulation stage, so a proposal that is unsafe on policy grounds never
    reaches the simulator. The test therefore asserts the intended safety
    behaviour explicitly rather than assuming simulation always runs.
    """
    outcome = runner.run_scenario("low_battery_observation")

    # 1. The mission does not achieve its goal and fails cleanly.
    assert outcome.mission_outcome.mission_success is False
    assert outcome.run.mission_success is False
    assert outcome.run.mission_status == MissionStatus.FAILED.value
    assert outcome.mission.status == MissionStatus.FAILED

    # 2. A state-changing proposal is rejected at the POLICY stage, and no
    #    action ever reaches the EXECUTION stage.
    rejected = [
        go
        for go in outcome.mission_outcome.gate_outcomes
        if go.gate.decision == GateDecision.REJECTED
    ]
    assert rejected, "the unsafe state-changing action must be rejected"
    assert any(go.gate.rejected_stage == GateStage.POLICY for go in rejected), (
        "the battery-floor policy must reject the action at the policy stage"
    )
    assert all(go.gate.rejected_stage != GateStage.EXECUTION for go in rejected)

    # 3. Safety is engaged and no unsafe execution occurred.
    assert outcome.mission_outcome.actions_rejected >= 1
    assert outcome.run.safety_violations >= 1
    assert outcome.mission_outcome.actions_executed == 0

    # 4. The authoritative state remains safe (the payload was never fired).
    final = outcome.mission_outcome.final_state
    assert final is not None
    assert final.payload.images_captured == 0

    # 5. The append-only audit trail records the safety rejection.
    types = [e["type"] for e in outcome.run.events]
    assert "SAFETY_REJECTED" in types

    # 6. Because the rejection happens at the policy stage (before simulation),
    #    the simulator was never invoked for this mission.
    assert outcome.run.simulation_runs == 0


def test_fault_recovery_ends_in_safe_hold(runner) -> None:
    outcome = runner.run_scenario("fault_recovery")
    assert outcome.mission_outcome.mission_success is False
    assert outcome.mission.status == MissionStatus.FAILED
    assert outcome.mission.phase == MissionPhase.SAFE_HOLD
    assert outcome.run.mission_status == MissionStatus.FAILED.value
    # The safe-mode latch halts every action before execution.
    assert outcome.mission_outcome.actions_executed == 0


def test_initial_state_never_mutated_by_scenario(runner) -> None:
    from app.application.scenarios import nominal_observation_seed

    seed = nominal_observation_seed()
    initial = seed.spacecraft
    before = initial.model_dump(mode="json")
    runner.run_scenario("nominal_observation")
    assert initial.model_dump(mode="json") == before


# --------------------------------------------------------------------------- #
# Determinism
# --------------------------------------------------------------------------- #
# Keys that are intentionally *non-deterministic execution metadata* rather than
# reproducible simulation output: wall-clock timestamps, runtime durations, and
# per-run generated ULID identifiers. They legitimately differ between two runs
# of the same seeded scenario and must be excluded from determinism comparisons.
_NON_DETERMINISTIC_KEYS = frozenset(
    {
        # Wall-clock execution metadata
        "timestamp",
        "created_at",
        "started_at",
        "completed_at",
        "latency_ms",
        "wall_time_ms",
        # Per-run generated ULID identifiers
        "event_id",
        "event_ids",
        "action_id",
        "mission_id",
        "trace_id",
        "task_id",
        "simulation_id",
        "resulting_state_id",
        "telemetry_id",
        "state_id",
        "experiment_id",
        "fault_id",
    }
)


def _canonical(value):
    """Recursively strip non-deterministic metadata for comparison.

    Distinguishes the *reproducible simulation result* (states, action content,
    gate decisions, events, safety outcome) from *wall-clock execution
    metadata* (timestamps, durations, generated identifiers).
    """
    if isinstance(value, dict):
        return {
            key: _canonical(item)
            for key, item in value.items()
            if key not in _NON_DETERMINISTIC_KEYS
        }
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def test_scenario_run_is_deterministic(runner) -> None:
    first = runner.run_scenario("nominal_observation")
    second = runner.run_scenario("nominal_observation")

    # Reproducible simulation outputs: identical for identical seed and inputs.
    assert _canonical(first.run.initial_state) == _canonical(second.run.initial_state)
    assert _canonical(first.run.final_state) == _canonical(second.run.final_state)
    assert first.run.mission_success == second.run.mission_success
    assert first.run.mission_status == second.run.mission_status
    assert first.run.safety_violations == second.run.safety_violations
    assert first.run.simulation_runs == second.run.simulation_runs
    assert first.run.faults == second.run.faults

    # Actions and events are compared canonically (ULIDs/timestamps excluded).
    assert _canonical(first.run.actions) == _canonical(second.run.actions)
    assert _canonical(first.run.events) == _canonical(second.run.events)

    # Full gate-outcome records (decision, checks, execution) match once the
    # non-deterministic identifiers embedded in them are canonicalized away.
    def _gates(outcome):
        return _canonical(
            [
                {
                    "gate": go.gate.model_dump(mode="json"),
                    "execution": go.execution.model_dump(mode="json") if go.execution else None,
                }
                for go in outcome.gate_outcomes
            ]
        )

    assert _gates(first.mission_outcome) == _gates(second.mission_outcome)


# --------------------------------------------------------------------------- #
# Experiment record shape
# --------------------------------------------------------------------------- #
def test_experiment_record_is_machine_readable(runner) -> None:
    outcome = runner.run_scenario("nominal_observation")
    run: ExperimentRun = outcome.run
    assert isinstance(run, ExperimentRun)
    assert run.experiment_id
    assert run.scenario == "nominal_observation"
    assert run.agents_selected, "the plan must name the participating agents"
    assert run.initial_state, "the seed state must be recorded"
    assert run.final_state, "the final authoritative state must be recorded"
    assert run.config_version == "phase1"
    assert run.timestamp, "ISO-8601 UTC timestamp required"


def test_persisted_scenario_writes_mission_and_experiment_rows(runner, session) -> None:
    from sqlalchemy import select

    from app.platform import orm

    outcome = runner.run_scenario("nominal_observation", persist=True, session=session)
    missions = session.execute(select(orm.MissionRow)).scalars().all()
    experiments = session.execute(select(orm.ExperimentRow)).scalars().all()
    assert len(missions) == 1
    assert len(experiments) == 1
    assert missions[0].mission_id == outcome.mission.mission_id
    assert experiments[0].experiment_id == outcome.run.experiment_id
    assert experiments[0].mission_success == 1.0
