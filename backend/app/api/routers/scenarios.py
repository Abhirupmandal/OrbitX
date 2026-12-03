"""Scenario/experiment endpoints.

Running a scenario executes the full deterministic pipeline (agents -> proposals
-> Execution Gate -> execution) and returns a machine-readable ``ExperimentRun``.
This is the API equivalent of the ``experiment_runner`` CLI used in Phase 1.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import get_application, get_db
from app.api.schemas import RunScenarioRequest, ScenarioSummary
from app.application.container import Application
from app.application.experiment_runner import ExperimentRunner
from app.application.scenarios import SCENARIOS
from app.domain.experiment import ExperimentRun

router = APIRouter(prefix="/scenarios", tags=["scenarios"])


@router.get("", response_model=list[ScenarioSummary])
def list_scenarios() -> list[ScenarioSummary]:
    """List the built-in deterministic scenarios."""
    summaries: list[ScenarioSummary] = []
    for name in sorted(SCENARIOS):
        seed = SCENARIOS[name]()
        summaries.append(
            ScenarioSummary(
                name=seed.scenario_name,
                mission_type=seed.mission_type,
                objective=seed.objective,
                target_id=seed.target_id,
                seed=seed.seed,
                human_approval_enabled=seed.human_approval_enabled,
            )
        )
    return summaries


@router.post("/run", response_model=ExperimentRun)
def run_scenario(
    request: RunScenarioRequest,
    app: Application = Depends(get_application),
    session: Session = Depends(get_db),
) -> ExperimentRun:
    """Run a named scenario and return its experiment record."""
    if request.name not in SCENARIOS:
        raise HTTPException(status_code=404, detail=f"unknown scenario '{request.name}'")
    runner = ExperimentRunner(app)
    outcome = runner.run_scenario(
        request.name,
        persist=request.persist,
        session=session if request.persist else None,
        overrides=request.overrides or None,
    )
    return outcome.run
