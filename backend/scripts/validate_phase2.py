"""End-to-end Phase 2 validation harness (Digital Twin & Spacecraft State Engine).

Runs the five documented deterministic twin scenarios (A-E) through the real
:class:`TwinStateEngine` and asserts the Phase 2 contracts:

    A  nominal          -> twin stays NOMINAL, no faults, no deviations
    B  battery          -> LOW_BATTERY fault drives SAFE, then explicit recovery
                           (recovery is NEVER autonomous)
    C  thermal          -> THERMAL_OVERHEAT fault + temperature deviation
    D  comms            -> COMMUNICATION_LOSS fault + comms deviation
    E  multi_fault      -> simultaneous battery + thermal faults aggregate to SAFE

It additionally asserts the cross-cutting invariants: telemetry quality is
explicit and quality-gated (observation, never authority), the simulator can
never mutate the twin, and scenarios are bit-for-bit reproducible (no
wall-clock dependence). Finally it records a small throughput baseline.

This is a validation script, not a test module: it exits non-zero if any check
fails and prints a machine-readable PASS/FAIL summary. Run it from ``backend/``
with ``python scripts/validate_phase2.py``.

All output here is explicitly synthetic (AGENTS.md §2.16-17, docs/RESEARCH.md).
"""
from __future__ import annotations

import dataclasses
import sys
import time
from pathlib import Path

# Allow direct invocation: ``python scripts/validate_phase2.py`` from ``backend/``.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application.twin_scenarios import run_twin_scenario, scenario_names  # noqa: E402
from app.application.twin_service import default_twin  # noqa: E402
from app.domain.enums import (  # noqa: E402
    StateProvenance,
    TelemetryQuality,
    TwinMode,
    UpdateKind,
)
from app.domain.telemetry import TelemetryRecord  # noqa: E402
from app.domain.twin import Provenance  # noqa: E402
from app.platform.errors import ValidationFailure  # noqa: E402
from app.platform.events import EventBus  # noqa: E402
from app.platform.ids import new_ulid  # noqa: E402
from app.twin import updates  # noqa: E402
from app.twin.engine import TwinStateEngine  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []

_TS = "2026-09-11T00:00:00Z"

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


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))


def _record(measurements: dict[str, float], *, sequence: int = 0) -> TelemetryRecord:
    return TelemetryRecord(
        telemetry_id=new_ulid(),
        spacecraft_id="SC-TWIN",
        sequence=sequence,
        timestamp=_TS,
        measurements=measurements,
    )


def _fresh_engine() -> TwinStateEngine:
    bus = EventBus(trace_id="twin-validation", persist=False)
    engine = TwinStateEngine(bus=bus)
    engine.initialize(default_twin("SC-TWIN"))
    return engine


def _run_scenarios() -> int:
    names = scenario_names()
    check(
        "scenario registry exposes the five twin scenarios A-E",
        names == ["twin_battery", "twin_comms", "twin_multi_fault", "twin_nominal", "twin_thermal"],
        f"names={names}",
    )

    # --- A: nominal ------------------------------------------------------- #
    a = run_twin_scenario("twin_nominal")
    check("A stays NOMINAL", a.final_mode == TwinMode.NOMINAL.value, f"mode={a.final_mode}")
    check("A has no active faults", a.fault_types == [], f"faults={a.fault_types}")
    check("A has no deviations", a.deviation_kinds == [], f"deviations={a.deviation_kinds}")
    check("A records a baseline snapshot", a.snapshot_count >= 1, f"snapshots={a.snapshot_count}")
    check("A emits TELEMETRY_RECEIVED", "TELEMETRY_RECEIVED" in a.event_types)

    # --- B: battery (explicit, never autonomous recovery) ----------------- #
    b = run_twin_scenario("twin_battery")
    step_modes = [str(s["mode"]) for s in b.steps]
    check("B triggers SAFE on the low-battery packet", TwinMode.SAFE.value in step_modes, f"modes={step_modes}")
    resolve_steps = [s for s in b.steps if s["action"] == "resolve"]
    check(
        "B resolves the LOW_BATTERY fault explicitly",
        bool(resolve_steps) and resolve_steps[-1].get("resolved") is True,
    )
    check("B ends with no unresolved faults", b.fault_types == [], f"faults={b.fault_types}")
    check(
        "B emits FAULT_ACTIVATED and FAULT_RESOLVED",
        "FAULT_ACTIVATED" in b.event_types and "FAULT_RESOLVED" in b.event_types,
    )

    # --- C: thermal ------------------------------------------------------- #
    c = run_twin_scenario("twin_thermal")
    check("C activates THERMAL_OVERHEAT", "THERMAL_OVERHEAT" in c.fault_types, f"faults={c.fault_types}")
    check(
        "C detects a temperature deviation",
        "TEMPERATURE_OUT_OF_RANGE" in c.deviation_kinds,
        f"deviations={c.deviation_kinds}",
    )
    check("C enters SAFE", c.final_mode == TwinMode.SAFE.value, f"mode={c.final_mode}")

    # --- D: comms --------------------------------------------------------- #
    d = run_twin_scenario("twin_comms")
    check("D activates COMMUNICATION_LOSS", "COMMUNICATION_LOSS" in d.fault_types, f"faults={d.fault_types}")
    check(
        "D detects a comms deviation",
        "COMMS_UNAVAILABLE" in d.deviation_kinds,
        f"deviations={d.deviation_kinds}",
    )

    # --- E: multi-fault --------------------------------------------------- #
    e = run_twin_scenario("twin_multi_fault")
    check(
        "E activates both LOW_BATTERY and THERMAL_OVERHEAT",
        "LOW_BATTERY" in e.fault_types and "THERMAL_OVERHEAT" in e.fault_types,
        f"faults={e.fault_types}",
    )
    check("E aggregates to SAFE", e.final_mode == TwinMode.SAFE.value, f"mode={e.final_mode}")
    return 0


def _check_determinism() -> None:
    for name in scenario_names():
        first = run_twin_scenario(name)
        second = run_twin_scenario(name)
        check(f"reproducible: {name}", dataclasses.asdict(first) == dataclasses.asdict(second))


def _check_quality_gating() -> None:
    engine = _fresh_engine()
    before = engine.current.state.power.battery_soc
    # Out-of-range measurement: must be classified, recorded, and NOT applied.
    assessment = engine.ingest(_record({**_NOMINAL, "battery_soc": 5.0}))
    check(
        "out-of-range telemetry is classified OUT_OF_RANGE",
        assessment.verdict == TelemetryQuality.OUT_OF_RANGE,
        f"verdict={assessment.verdict}",
    )
    check(
        "out-of-range telemetry never mutates authoritative battery state",
        engine.current.state.power.battery_soc == before,
        f"soc={engine.current.state.power.battery_soc}",
    )
    check(
        "quality verdict is recorded on the twin (never silently dropped)",
        engine.current.telemetry_quality is not None
        and engine.current.telemetry_quality.verdict == TelemetryQuality.OUT_OF_RANGE,
    )


def _check_no_autonomous_recovery() -> None:
    engine = _fresh_engine()
    engine.ingest(_record({**_NOMINAL, "battery_soc": 0.10, "battery_energy_wh": 100.0}))
    check("low battery enters SAFE", engine.current.mode == TwinMode.SAFE)
    engine.ingest(_record({**_NOMINAL, "battery_soc": 0.90, "battery_energy_wh": 900.0}))
    check(
        "a healthy packet does NOT autonomously leave SAFE",
        engine.current.mode == TwinMode.SAFE,
        f"mode={engine.current.mode}",
    )
    engine.request_recovery()
    check(
        "explicit recovery request moves to RECOVERY",
        engine.current.mode == TwinMode.RECOVERY,
        f"mode={engine.current.mode}",
    )


def _check_simulator_isolation() -> None:
    engine = _fresh_engine()
    version_before = engine.current.version
    sim_update = updates.update_from(
        update_id=new_ulid(),
        spacecraft_id="SC-TWIN",
        kind=UpdateKind.SIMULATED,
        timestamp=_TS,
        sim_time_s=engine.current.sim_time_s + 1.0,
        provenance=Provenance(kind=StateProvenance.PREDICTED, source="validation", timestamp=_TS),
        fields={"power.battery_soc": 0.40},
    )
    raised = False
    try:
        updates.apply_update(engine.current, sim_update)
    except ValidationFailure:
        raised = True
    check("state update engine rejects SIMULATED updates", raised)
    check(
        "rejected simulation leaves the twin version unchanged",
        engine.current.version == version_before,
        f"version={engine.current.version}",
    )


def _performance_baseline() -> None:
    engine = _fresh_engine()
    iterations = 500
    start = time.perf_counter()
    for i in range(iterations):
        engine.ingest(_record(_NOMINAL, sequence=i))
    elapsed = time.perf_counter() - start
    per_packet_ms = (elapsed / iterations) * 1000.0
    print(f"[INFO] performance: {iterations} ingests in {elapsed:.3f}s ({per_packet_ms:.4f} ms/packet)")
    # Each ingest runs the full pipeline: Pydantic validation, copy-on-write clone,
    # health recompute, fault detection, transition evaluation, and (on a version
    # change) an immutable snapshot. The bound is intentionally generous to avoid a
    # flaky assertion on shared CI hardware; the point is "single-digit ms/packet".
    check("ingestion stays under 5 ms/packet", per_packet_ms < 5.0, f"{per_packet_ms:.4f} ms")


def main() -> int:
    _run_scenarios()
    _check_determinism()
    _check_quality_gating()
    _check_no_autonomous_recovery()
    _check_simulator_isolation()
    _performance_baseline()

    failed = [name for name, ok, _ in RESULTS if not ok]
    print()
    print(f"scenarios: {len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("failed:", ", ".join(failed))
        return 1
    print("PHASE 2 END-TO-END VALIDATION: ALL SCENARIOS A-E AND INVARIANTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
