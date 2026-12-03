"""Tests for the Phase 2 §12 deterministic twin scenarios (A–E).

The scenarios are deterministic, synthetic research runs (AGENTS.md §2.16–17).
Each test drives a fresh engine through a fixed step sequence and asserts the
machine-readable outcome is correct and reproducible.
"""
from __future__ import annotations

import pytest

from app.application.twin_scenarios import (
    TwinScenarioRun,
    run_twin_scenario,
    scenario_names,
)


@pytest.fixture()
def nominal() -> TwinScenarioRun:
    return run_twin_scenario("twin_nominal")


@pytest.fixture()
def battery() -> TwinScenarioRun:
    return run_twin_scenario("twin_battery")


@pytest.fixture()
def thermal() -> TwinScenarioRun:
    return run_twin_scenario("twin_thermal")


@pytest.fixture()
def comms() -> TwinScenarioRun:
    return run_twin_scenario("twin_comms")


@pytest.fixture()
def multi() -> TwinScenarioRun:
    return run_twin_scenario("twin_multi_fault")


def test_scenario_registry_is_deterministic() -> None:
    assert scenario_names() == [
        "twin_battery",
        "twin_comms",
        "twin_multi_fault",
        "twin_nominal",
        "twin_thermal",
    ]


def test_unknown_scenario_raises() -> None:
    with pytest.raises(ValueError):
        run_twin_scenario("no_such_scenario")


# --- Scenario A: nominal ---------------------------------------------------- #
def test_nominal_stays_healthy(nominal: TwinScenarioRun) -> None:
    assert nominal.final_mode == "NOMINAL"
    assert nominal.overall_health == "NOMINAL"
    assert nominal.fault_types == []
    assert nominal.deviation_kinds == []
    assert nominal.synthetic is True


def test_nominal_records_events(nominal: TwinScenarioRun) -> None:
    types = set(nominal.event_types)
    assert "SNAPSHOT_CREATED" in types
    assert "STATE_UPDATED" in types
    assert "TELEMETRY_RECEIVED" in types


# --- Scenario B: battery + explicit recovery -------------------------------- #
def test_battery_activates_fault_then_recovery(battery: TwinScenarioRun) -> None:
    assert battery.final_mode == "NOMINAL"
    assert battery.overall_health == "NOMINAL"
    assert battery.fault_types == []  # resolved
    steps = battery.steps
    assert steps[0]["mode"] == "SAFE"
    assert steps[0]["version"] == 1
    # The explicit recovery step transitions SAFE -> RECOVERY.
    assert any(s["action"] == "recovery" for s in steps)
    # The resolve step marks the fault terminal.
    resolve = [s for s in steps if s["action"] == "resolve"]
    assert resolve and resolve[0]["resolved"] is True


def test_battery_never_autonomous_recovery(battery: TwinScenarioRun) -> None:
    # The twin must NOT return to NOMINAL from SAFE without the explicit
    # recovery disposition: the second ingest (charged battery) still holds SAFE.
    charged_ingest = [s for s in battery.steps if s["action"] == "ingest"]
    assert charged_ingest[1]["mode"] == "SAFE"
    recovery = [s for s in battery.steps if s["action"] == "recovery"]
    assert recovery and recovery[0]["mode"] == "RECOVERY"


# --- Scenario C: thermal ---------------------------------------------------- #
def test_thermal_activates_fault_and_deviation(thermal: TwinScenarioRun) -> None:
    assert thermal.final_mode == "SAFE"
    assert thermal.overall_health == "FAULT"
    assert thermal.fault_types == ["THERMAL_OVERHEAT"]
    assert "TEMPERATURE_OUT_OF_RANGE" in thermal.deviation_kinds


# --- Scenario D: comms ------------------------------------------------------ #
def test_comms_activates_fault_and_deviation(comms: TwinScenarioRun) -> None:
    assert comms.final_mode == "SAFE"
    assert comms.overall_health == "FAULT"
    assert comms.fault_types == ["COMMUNICATION_LOSS"]
    assert "COMMS_UNAVAILABLE" in comms.deviation_kinds


# --- Scenario E: multi-fault ------------------------------------------------ #
def test_multi_fault_aggregates_to_safe(multi: TwinScenarioRun) -> None:
    assert multi.final_mode == "SAFE"
    assert multi.overall_health == "FAULT"
    assert set(multi.fault_types) == {"LOW_BATTERY", "THERMAL_OVERHEAT"}
    assert "TEMPERATURE_OUT_OF_RANGE" in multi.deviation_kinds


# --- Determinism / reproducibility ------------------------------------------ #
@pytest.mark.parametrize("name", scenario_names())
def test_scenario_run_is_reproducible(name: str) -> None:
    first = run_twin_scenario(name)
    second = run_twin_scenario(name)
    assert first == second


@pytest.mark.parametrize("name", scenario_names())
def test_scenario_record_is_machine_readable(name: str) -> None:
    record = run_twin_scenario(name)
    for field in (
        "scenario",
        "description",
        "spacecraft_id",
        "synthetic",
        "steps",
        "final_mode",
        "final_version",
        "overall_health",
        "fault_types",
        "deviation_kinds",
        "snapshot_count",
        "event_types",
    ):
        assert hasattr(record, field)
    assert record.synthetic is True
    assert record.spacecraft_id == "SC-TWIN"
