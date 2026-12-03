"""Phase 2 §21 deterministic twin scenarios (A–E) and their runner.

Each scenario drives one fresh :class:`TwinStateEngine` through a fixed,
deterministic sequence of telemetry packets / DERIVED updates / explicit
operator dispositions, and records the outcome as a machine-readable
:class:`TwinScenarioRun` (research support, docs/RESEARCH.md §5).

The five scenarios exercise the Phase 2 contracts end-to-end:

- **A. nominal**          — healthy telemetry; twin stays NOMINAL, no faults.
- **B. battery**          — LOW_BATTERY fault, SAFE mode, then *explicit*
                            recovery disposition + fault resolution (recovery
                            is never autonomous).
- **C. thermal**          — THERMAL_OVERHEAT fault + TEMPERATURE_OUT_OF_RANGE
                            deviation, SAFE mode.
- **D. comms**            — COMMUNICATION_LOSS fault + COMMS_UNAVAILABLE
                            deviation, SAFE mode.
- **E. multi_fault**      — simultaneous battery + thermal faults; worst-health
                            aggregation, SAFE mode.

Everything is synthetic by construction (AGENTS.md §2.16–17): these are research
twin runs, not flight telemetry, and every run carries ``synthetic=True``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.application.twin_service import default_twin
from app.domain.enums import LinkStatus, StateProvenance, UpdateKind
from app.domain.telemetry import TelemetryRecord
from app.domain.twin import Provenance
from app.platform.events import EventBus
from app.platform.ids import new_ulid
from app.twin import health as health_model
from app.twin import updates
from app.twin.engine import TwinStateEngine

#: Canonical ISO-8601 UTC timestamp for all synthetic scenario steps. A single
#: fixed timestamp keeps every run deterministic (no wall-clock involvement).
_TS = "2026-09-11T00:00:00Z"


@dataclass
class ScenarioStep:
    """One deterministic step of a twin scenario.

    ``action`` is one of ``ingest`` (telemetry packet), ``derived`` (DERIVED
    state update), ``recovery`` (explicit recovery disposition), or ``resolve``
    (explicit fault resolution).
    """

    action: str
    measurements: dict[str, float] | None = None
    fields: dict[str, object] | None = None
    fault_id: str | None = None


@dataclass
class TwinScenarioRun:
    """Machine-readable record of one deterministic twin scenario run."""

    scenario: str
    description: str
    spacecraft_id: str
    synthetic: bool = True
    steps: list[dict[str, object]] = field(default_factory=list)
    final_mode: str = ""
    final_version: int = 0
    overall_health: str = ""
    fault_types: list[str] = field(default_factory=list)
    deviation_kinds: list[str] = field(default_factory=list)
    snapshot_count: int = 0
    event_types: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Scenario step definitions (deterministic, ordered)
# --------------------------------------------------------------------------- #
_NOMINAL: dict[str, float] = {
    "orbit_altitude_m": 600_000.0,
    "orbit_phase_rad": 0.5,
    "battery_soc": 0.90,
    "battery_energy_wh": 900.0,
    "generation_w": 120.0,
    "consumption_w": 30.0,
    "thermal_temperature_k": 290.0,
    "comms_latency_s": 0.2,
    "payload_images_captured": 2.0,
}


def _scenario_a() -> list[ScenarioStep]:
    """Nominal: two healthy telemetry packets; twin evolves without faults."""
    return [ScenarioStep(action="ingest", measurements=_NOMINAL)] * 2


def _scenario_b() -> list[ScenarioStep]:
    """Battery: low-SOC fault, SAFE hold, then explicit recovery + resolution."""
    low: dict[str, float] = {**_NOMINAL, "battery_soc": 0.10, "battery_energy_wh": 100.0}
    charged: dict[str, float] = {**_NOMINAL, "battery_soc": 0.90, "battery_energy_wh": 900.0}
    return [
        ScenarioStep(action="ingest", measurements=low),
        ScenarioStep(action="ingest", measurements=charged),
        ScenarioStep(action="recovery"),
        ScenarioStep(action="resolve", fault_id="fault:SC-TWIN:LOW_BATTERY:1"),
    ]


def _scenario_c() -> list[ScenarioStep]:
    """Thermal: temperature above the 330 K limit -> fault + deviation + SAFE."""
    hot: dict[str, float] = {**_NOMINAL, "thermal_temperature_k": 400.0}
    return [ScenarioStep(action="ingest", measurements=_NOMINAL), ScenarioStep(action="ingest", measurements=hot)]


def _scenario_d() -> list[ScenarioStep]:
    """Comms: link DOWN via DERIVED update -> fault + deviation + SAFE."""
    return [
        ScenarioStep(action="ingest", measurements=_NOMINAL),
        ScenarioStep(action="derived", fields={"comms.link_status": LinkStatus.DOWN}),
    ]


def _scenario_e() -> list[ScenarioStep]:
    """Multi-fault: simultaneous low battery and thermal overheat."""
    bad: dict[str, float] = {
        **_NOMINAL,
        "battery_soc": 0.10,
        "battery_energy_wh": 100.0,
        "thermal_temperature_k": 400.0,
    }
    return [ScenarioStep(action="ingest", measurements=_NOMINAL), ScenarioStep(action="ingest", measurements=bad)]


_SCENARIOS: dict[str, tuple[str, list[ScenarioStep]]] = {
    "twin_nominal": ("Healthy telemetry keeps the twin NOMINAL with no faults.", _scenario_a()),
    "twin_battery": (
        "LOW_BATTERY fault drives SAFE; explicit recovery + resolution restores NOMINAL.",
        _scenario_b(),
    ),
    "twin_thermal": ("THERMAL_OVERHEAT fault and a temperature deviation drive SAFE.", _scenario_c()),
    "twin_comms": ("COMMUNICATION_LOSS fault and a comms deviation drive SAFE.", _scenario_d()),
    "twin_multi_fault": ("Simultaneous battery + thermal faults aggregate to SAFE.", _scenario_e()),
}


def scenario_names() -> list[str]:
    """Return the sorted twin scenario names (deterministic registry view)."""
    return sorted(_SCENARIOS)


def run_twin_scenario(name: str) -> TwinScenarioRun:
    """Run one deterministic twin scenario on a fresh engine and record it."""
    if name not in _SCENARIOS:
        raise ValueError(f"unknown twin scenario '{name}'")
    description, steps = _SCENARIOS[name]

    bus = EventBus(trace_id=f"twin-scenario:{name}", persist=False)
    engine = TwinStateEngine(bus=bus)
    twin = engine.initialize(default_twin("SC-TWIN"))

    record = TwinScenarioRun(scenario=name, description=description, spacecraft_id="SC-TWIN")
    for step in steps:
        entry: dict[str, object] = {"action": step.action}
        if step.action == "ingest":
            assert step.measurements is not None
            record_packet = TelemetryRecord(
                telemetry_id=new_ulid(),
                spacecraft_id="SC-TWIN",
                sequence=len(record.steps),
                timestamp=_TS,
                measurements=step.measurements,
            )
            engine.ingest(record_packet)
            entry["measurements"] = step.measurements
        elif step.action == "derived":
            assert step.fields is not None
            update = updates.update_from(
                update_id=new_ulid(),
                spacecraft_id="SC-TWIN",
                kind=UpdateKind.DERIVED,
                timestamp=_TS,
                sim_time_s=twin.sim_time_s + 1.0,
                provenance=Provenance(
                    kind=StateProvenance.ESTIMATED,
                    source=f"scenario:{name}",
                    timestamp=_TS,
                ),
                fields=step.fields,
            )
            engine.apply_state_update(update)
            entry["fields"] = step.fields
        elif step.action == "recovery":
            engine.request_recovery()
            entry["explicit"] = True
        elif step.action == "resolve":
            assert step.fault_id is not None
            ok = engine.resolve_fault(step.fault_id)
            entry["fault_id"] = step.fault_id
            entry["resolved"] = ok
        else:  # pragma: no cover - defensive
            raise ValueError(f"unknown scenario step action '{step.action}'")
        twin = engine.current
        entry["version"] = twin.version
        entry["mode"] = twin.mode.value
        record.steps.append(entry)

    # Summarize the final twin into the machine-readable record.
    twin = engine.current
    record.final_mode = twin.mode.value
    record.final_version = twin.version
    record.overall_health = health_model.overall_health(twin.health).value
    record.fault_types = [f.fault_type for f in twin.faults if not f.resolved]
    record.deviation_kinds = sorted({d.kind.value for d in twin.deviations})
    record.snapshot_count = len(twin.snapshots)
    record.event_types = sorted({e.type.value for e in bus.events()})
    return record


__all__ = [
    "ScenarioStep",
    "TwinScenarioRun",
    "run_twin_scenario",
    "scenario_names",
]
