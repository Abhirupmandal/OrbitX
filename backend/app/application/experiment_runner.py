"""Experiment runner: executes a named scenario end-to-end and records results.

Every run yields a fully populated :class:`ExperimentRun` — the machine-readable
artifact required by the research contract (docs/RESEARCH.md §5). The runner can
operate with or without persistence; persistence is opt-in so unit tests stay
fast and hermetic.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.application.container import Application
from app.application.scenarios import SCENARIOS
from app.domain.enums import GateStage, MissionType, Priority
from app.domain.experiment import ExperimentRun
from app.domain.mission import Mission, MissionConstraints, MissionGoal
from app.platform import orm
from app.platform.errors import NotFoundError
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid


@dataclass
class ExperimentOutcome:
    """The experiment record plus the live mission outcome (for assertions)."""

    run: ExperimentRun
    mission: Mission
    mission_outcome: Any


@dataclass
class ExperimentRunner:
    """Executes deterministic scenarios and produces experiment records."""

    app: Application

    def run_scenario(
        self,
        name: str,
        *,
        persist: bool = False,
        session: Session | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> ExperimentOutcome:
        """Run scenario ``name`` from a fresh, deterministic seed."""
        seed_fn = SCENARIOS.get(name)
        if seed_fn is None:
            raise NotFoundError(f"unknown scenario '{name}'", details={"scenario": name})

        seed = seed_fn()
        if overrides:
            for key, value in overrides.items():
                setattr(seed, key, value)

        mission = Mission(
            mission_id=new_ulid(),
            mission_type=MissionType(seed.mission_type),
            goal=MissionGoal(
                objective=seed.objective,
                target_id=seed.target_id,
                success_criteria=["capture_image"],
            ),
            constraints=MissionConstraints(
                max_duration_s=600.0,
                min_battery_soc=seed.mission_battery_floor,
                require_target_visibility=True,
                max_actions=16,
            ),
            spacecraft_id=seed.spacecraft.spacecraft_id,
            priority=Priority.HIGH,
            created_at=utc_now_iso(),
        )

        started = time.monotonic()
        runtime = self.app.build_runtime(
            mission_id=mission.mission_id,
            session=session,
            persist=persist,
            human_approval_enabled=seed.human_approval_enabled,
        )

        if persist and session is not None:
            self.app.persist_mission(mission, session)
        self.app.record_telemetry(
            seed.spacecraft, mission_id=mission.mission_id, sequence=0, session=session, bus=runtime.bus
        )
        self.app.record_state(seed.spacecraft, mission_id=mission.mission_id, session=session)

        outcome = runtime.orchestrator.run_mission(
            mission, seed.spacecraft, context=seed.context, faults=seed.faults
        )

        final_state = outcome.final_state or seed.spacecraft
        self.app.record_telemetry(
            final_state, mission_id=mission.mission_id, sequence=1, session=session, bus=runtime.bus
        )
        self.app.record_state(final_state, mission_id=mission.mission_id, session=session)

        if persist and session is not None:
            # The mission row was inserted before execution (``persist_mission``);
            # update it in place with the post-run status rather than inserting a
            # second row with the same primary key.
            row = session.get(orm.MissionRow, mission.mission_id)
            if row is not None:
                row.status = mission.status.value
                row.payload = mission.model_dump(mode="json")
                row.started_at = mission.started_at
                row.completed_at = mission.completed_at
            session.flush()

        wall_ms = int((time.monotonic() - started) * 1000)
        run = self._to_run(name, seed, mission, outcome, runtime.bus.events(), wall_ms)

        if persist and session is not None:
            session.add(
                orm.ExperimentRow(
                    experiment_id=run.experiment_id,
                    name=name,
                    scenario=name,
                    mission_id=mission.mission_id,
                    seed=run.seed,
                    mission_success=1.0 if run.mission_success else 0.0,
                    payload=run.model_dump(mode="json"),
                    timestamp=run.timestamp,
                )
            )
            session.flush()

        return ExperimentOutcome(run=run, mission=mission, mission_outcome=outcome)

    # --- conversion ---
    def _to_run(
        self,
        name: str,
        seed,
        mission: Mission,
        outcome,
        events: list,
        wall_ms: int,
    ) -> ExperimentRun:
        simulation_runs = sum(
            1
            for go in outcome.gate_outcomes
            if go.gate.check(GateStage.SIMULATION) is not None
        )
        return ExperimentRun(
            experiment_id=new_ulid(),
            mission=mission.mission_type.value,
            scenario=name,
            agents_selected=[r.agent_id for r in outcome.agent_results],
            initial_state=seed.spacecraft.model_dump(mode="json"),
            final_state=(outcome.final_state or seed.spacecraft).model_dump(mode="json"),
            faults=[f.model_dump() if hasattr(f, "model_dump") else dict(f) for f in seed.faults],
            actions=[go.action.model_dump(mode="json") for go in outcome.gate_outcomes],
            mission_success=outcome.mission_success,
            mission_status=mission.status.value,
            safety_violations=outcome.safety_violations,
            events=[e.model_dump(mode="json") for e in events],
            latency_ms=wall_ms,
            simulation_runs=simulation_runs,
            seed=seed.seed,
            config_version="phase1",
            timestamp=utc_now_iso(),
        )
