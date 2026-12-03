"""Experiment / scenario run records (docs/RESEARCH.md §5)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ExperimentRun(BaseModel):
    """Structured, machine-readable output of one scenario execution."""

    model_config = ConfigDict(extra="forbid")

    experiment_id: str
    mission: str
    scenario: str
    agents_selected: list[str] = Field(default_factory=list)
    initial_state: dict[str, Any] = Field(default_factory=dict)
    final_state: dict[str, Any] = Field(default_factory=dict)
    faults: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    mission_success: bool = False
    mission_status: str = "UNKNOWN"
    safety_violations: int = 0
    events: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: int = 0
    simulation_runs: int = 0
    seed: int | None = None
    config_version: str = "phase1"
    timestamp: str = ""
