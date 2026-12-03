# Phase 2 — Digital Twin & Spacecraft State Engine (documentation of the implemented system)

Status: **complete** (implementation + validation).

This document describes the **actual, implemented** Phase 2 subsystem — not an
aspiration. Where the implementation intentionally simplifies a later-phase design,
that is stated explicitly. Phase 2 adds a coherent, continuously evolving,
machine-readable **Digital Twin** for a spacecraft, built entirely from
deterministic software with **no LLM anywhere** ([`AGENTS.md`](../AGENTS.md) §2,
[`docs/ROADMAP.md`](ROADMAP.md) M1). Phase 1 remains frozen and unchanged
([`docs/PHASE_1.md`](PHASE_1.md)); every Phase 1 test still passes.

---

## 1. Overview

Phase 2 turns the Phase 1 state model into an explicit **state engine**. It
introduces five distinct, provenance-typed state concepts and keeps them
separate; ingests telemetry as *observation, never authority*; derives health and
faults deterministically; blocks or permits mode transitions through an explicit
transition graph that **never recovers autonomously**; snapshots every state
version immutably for deterministic replay; and detects deviations from expected
behaviour. Simulation remains isolated: the twin is never mutated by the
simulator.

The research contract is unchanged: deterministic aerospace mathematics, safety
limits, and command validation are deterministic software; an LLM never touches
state-changing decisions and never bypasses the safety layer.

## 2. Scope and boundaries

Implemented:

- A `DigitalTwin` container holding the full spacecraft state plus health, faults,
  deviations, snapshots, provenance, version, and mode.
- A typed **provenance** model separating five state concepts.
- A **telemetry ingestion** pipeline with an explicit, never-silent quality model.
- A **state update engine** that distinguishes update kinds and refuses to apply
  simulator output to the twin.
- Deterministic per-subsystem **health** and **fault** models.
- An explicit **state-transition** model with no autonomous recovery.
- Immutable, versioned **snapshots** and deterministic **replay**.
- A **difference / deviation** engine.
- A **twin ↔ simulator** separation layer (clone-in, prediction provenance out).
- New **event types** for the state engine.
- Minimal **HTTP API** extensions (twin state, ingestion, health, faults,
  deviations, snapshots, replay).
- Deterministic scenarios A–E and their tests.
- Persistence: 5 new ORM tables + a Phase 2 Alembic migration.
- This document.

Explicitly **out of scope** for Phase 2 (later phases, per roadmap):

- Any LLM / model provider / RAG / memory / Meta-Agent / dynamic team formation.
- Frontend, WebSockets, streaming telemetry transport, constellation concepts.
- A validated flight-dynamics engine — the Phase 1 simulator remains lightweight
  and explicitly non-flight ([`docs/SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md)).
- Fuzzy/probabilistic state estimation: estimates are deterministic, model-based
  derivations, not filter-derived uncertainty distributions.

## 3. Repository layout (additions)

```
backend/
  app/
    domain/
      twin.py             # Provenance, HealthReport, ActiveFault, SnapshotRef, Deviation, …
      digital_twin.py     # DigitalTwin container (state + health + faults + snapshots)
      enums.py            # + StateProvenance, TelemetryQuality, TwinMode, SubsystemName,
                          #   SubsystemHealth, UpdateKind, DeviationKind, FaultType, new EventTypes
    twin/
      engine.py           # TwinStateEngine: the deterministic state pipeline
      telemetry.py        # schema, quality assessment, timestamp validation
      updates.py          # state update engine + telemetry path map
      health.py           # per-subsystem health + fault detection/activation
      transitions.py      # transition graph + evaluate/apply
      snapshots.py        # immutable snapshots + deterministic replay
      differences.py      # state difference + deviation detection
      simulator.py        # twin ↔ simulator projection (isolation)
    application/
      twin_service.py     # owns/drives twins for the running process
      twin_scenarios.py   # deterministic twin scenarios A–E + runner
    api/routers/
      twin.py             # twin HTTP endpoints
  tests/
    test_twin.py          # Digital Twin / state engine unit + integration tests
    test_twin_scenarios.py# scenario A–E tests
  alembic/versions/
    a1c2d3e4f5a6_phase2_digital_twin.py  # 5 new tables
```

## 4. Five state concepts and typed provenance

The twin keeps five state concepts **explicitly separate** through
`StateProvenance` ([`backend/app/domain/enums.py`](../backend/app/domain/enums.py)):

| Provenance | Meaning | Authority |
| --- | --- | --- |
| `OBSERVED` | Direct telemetry measurements | **Never** authoritative |
| `ESTIMATED` | Best-estimate values derived deterministically from measurements/models | Derived |
| `PREDICTED` | Simulator output | Synthetic, never authoritative |
| `EXECUTED` | Post-approval results of executed actions | Authoritative |
| `TWIN` | The coherent combination maintained by the twin itself | Coherent state |

Each value carries a `Provenance` record (`kind`, `source`, `timestamp`) so the
origin of every number is machine-readable and auditable. Telemetry arriving as
`OBSERVED` is quality-gated and recorded, but it is treated as an observation —
the authority of the twin comes from the deterministic state engine, not from a
raw measurement.

## 5. The Digital Twin model

[`backend/app/domain/digital_twin.py`](../backend/app/domain/digital_twin.py) —
`DigitalTwin` is a Pydantic v2 container combining:

- the full spacecraft `SpacecraftState` (orbit, attitude, power, thermal, comms,
  payload);
- `health`: a per-subsystem report map;
- `faults`: active/unresolved `ActiveFault` records;
- `deviations`: detected `Deviation` records;
- `snapshots`: immutable `SnapshotRef`s;
- `provenance`, `version` (monotonic), and `mode` (`TwinMode`).

It provides copy-on-write helpers (`clone`, `set_provenance`, `add_fault`,
`add_deviation`, `add_snapshot`, `resolve_fault`) so the engine can evolve state
without mutating prior versions. Faults deduplicate by `fault_id`; resolution is
**terminal** (a resolved fault is not re-opened; the health model tracks resolved
fault types to avoid re-raising them).

## 6. Telemetry ingestion (observation, never authority)

[`backend/app/twin/telemetry.py`](../backend/app/twin/telemetry.py) —

- `TELEMETRY_SCHEMA` declares nine flattened measurements with `(min, max, unit)`
  bounds: `orbit_altitude_m`, `orbit_phase_rad`, `battery_soc`,
  `battery_energy_wh`, `generation_w`, `consumption_w`, `thermal_temperature_k`,
  `comms_latency_s`, `payload_images_captured`.
- `validate_telemetry_timestamp` enforces a well-formed ISO-8601 timestamp.
- `assess_telemetry_quality` returns a `TelemetryQualityAssessment` for **every**
  sample, ranking the worst verdict across measurements:

  `VALID` < `MISSING` < `STALE` < `OUT_OF_RANGE` < `INVALID`.

  A sample older than `DEFAULT_STALE_AFTER_S = 60.0` (simulation seconds) is
  `STALE`; a non-finite value is `INVALID`; an absent measurement is `MISSING`
  (never silently dropped); a value outside its declared bounds is
  `OUT_OF_RANGE`.
- `provenance_from_telemetry` produces an `OBSERVED` provenance record.

The `TwinStateEngine.ingest` pipeline is:

```
timestamp validation → quality assessment → TELEMETRY_RECEIVED event
→ normalize/coerce → quality-gated state update → STATE_UPDATED event → refresh
```

Only `VALID` measurements are eligible to update state; non-valid samples are
**recorded (classified) and never applied**, so nothing is discarded silently and
a bad packet cannot corrupt the twin. Ingestion never raises for modelled quality
problems; a structurally invalid packet raises `ValidationFailure` (returned as
HTTP 422).

## 7. State update engine

[`backend/app/twin/updates.py`](../backend/app/twin/updates.py) —

- `UpdateKind` distinguishes `TELEMETRY`, `DERIVED`, `SIMULATED`, and `EXECUTED`.
- `TELEMETRY_PATH_MAP` maps each of the nine measurements to a canonical dotted
  state path.
- `apply_update` applies an authoritative update and bumps the version. It
  **rejects** `SIMULATED` updates outright (simulator output may never mutate the
  twin), and rejects unknown paths and empty field sets (fail-closed).
- `apply_simulated` computes a **projection on a clone** without touching the
  twin — used only for what-if analysis.
- `update_from` / `telemetry_fields` translate telemetry measurements into typed
  state fields.

Because `apply_update` requires `TELEMETRY`, `DERIVED`, or `EXECUTED`, the twin can
only ever be changed by observation (quality-gated), by deterministic derivation,
or by post-approval execution results.

## 8. Health model

[`backend/app/twin/health.py`](../backend/app/twin/health.py) computes a
deterministic `HealthReport` for each of six subsystems
(`SubsystemName`: `ORBIT`, `ATTITUDE`, `POWER`, `THERMAL`, `COMMUNICATION`,
`PAYLOAD`). Thresholds:

| Constant | Value | Effect |
| --- | --- | --- |
| `POWER_CRITICAL_SOC` | `0.15` | POWER → `FAULT` |
| `POWER_WARNING_SOC` | `0.30` | POWER → `DEGRADED` |
| `THERMAL_WARNING_K` | `5.0` | margin below limit → `DEGRADED` |
| `COMMS_UP_PACKET_LOSS` | `0.01` | COMMS → `DEGRADED` |

`all_subsystem_health` returns the full map; `overall_health` aggregates it to a
single `SubsystemHealth` (worst-wins). Active faults force the owning subsystem to
`FAULT` health regardless of raw values.

## 9. Fault model

The five deterministic fault types are:

`LOW_BATTERY`, `THERMAL_OVERHEAT`, `ATTITUDE_DEGRADATION`, `COMMUNICATION_LOSS`,
`POWER_GENERATION_DROP`.

`detect_faults` derives the faults that *should* be active from current state
(e.g. `battery_soc < 0.15` → `LOW_BATTERY`; `temperature_k` above the thermal
limit → `THERMAL_OVERHEAT`; an invalid attitude → `ATTITUDE_DEGRADATION`; link
`DOWN` → `COMMUNICATION_LOSS`; `nominal_generation_w < 80` →
`POWER_GENERATION_DROP`). `activate_detected_faults` is copy-on-write and skips
fault types already tracked (including resolved ones — resolution is terminal).
Fault IDs are deterministic: `fault:{spacecraft_id}:{fault_type}:{version}`, so
the same state always yields the same identifiers (reproducibility).

## 10. State transition model (no autonomous recovery)

[`backend/app/twin/transitions.py`](../backend/app/twin/transitions.py) — modes are
`NOMINAL`, `DEGRADED`, `SAFE`, `FAULT`, `RECOVERY`, governed by
`ALLOWED_TRANSITIONS`. `evaluate_transition` returns a `TransitionDecision`
(allowed?, from, to, reason) with `explicit_recovery` support:

- Degradation is automatic and deterministic (health-driven).
- **Recovery is never autonomous.** Leaving `SAFE`/`FAULT` requires an explicit
  recovery request (`request_recovery` → `explicit_recovery=True`); otherwise the
  transition is refused.
- `RECOVERY` is held until the twin returns to `NOMINAL`, preventing premature
  return to normal operations.

`apply_transition` returns the new mode. Every transition emits
`STATE_TRANSITIONED`.

## 11. Snapshots and deterministic replay

[`backend/app/twin/snapshots.py`](../backend/app/twin/snapshots.py) —

- `create_snapshot` captures an **immutable, versioned** `SnapshotRef` (state,
  health, provenance, `sim_time_s`, timestamp) and emits `SNAPSHOT_CREATED`.
- `snapshot_at` returns the nearest snapshot at or before a simulation time;
  `reconstruct_at` reconstructs the state at that time from snapshots.
- `replay` deterministically reconstructs the twin at a target `sim_time_s` from
  the recorded snapshots. Wall-clock time is **never** an input to replay —
  `sim_time_s` is the only temporal basis, so replay is reproducible.

## 12. Difference and deviation engine

[`backend/app/twin/differences.py`](../backend/app/twin/differences.py) —

- `difference` / `compare_states` produce deterministic `StateDifference` records
  (expected vs actual, delta, severity, unit) over intersecting keys.
- `detect_deviations` finds six deterministic deviation kinds:

  | Kind | Trigger |
  | --- | --- |
  | `BATTERY_DRAIN_TOO_FAST` | drain rate above the expected budget |
  | `TEMPERATURE_OUT_OF_RANGE` | temperature above the thermal limit |
  | `POINTING_ERROR` | attitude error above `POINTING_ERROR_DEG = 5.0` |
  | `COMMS_UNAVAILABLE` | link `DOWN` or packet loss ≥ `1.0` |
  | `STALE_TELEMETRY` | last telemetry older than `STALE_TELEMETRY_S = 60.0` |
  | `GENERATION_BELOW_EXPECTED` | generation short by more than `GENERATION_MARGIN_W = 5.0` |

  Deviation IDs are deterministic: `dev:{spacecraft_id}:{kind}:{version}`. Detection
  is a pure function (no mutation of the input twin) and deduplicates by kind.

## 13. Twin ↔ simulator separation

[`backend/app/twin/simulator.py`](../backend/app/twin/simulator.py) enforces the
Phase 2 §11 separation:

- `project_for_simulation` returns **clones** of the state and twin for the
  simulator to operate on; the authoritative twin is never passed by reference.
- `prediction_provenance` tags simulator output as `PREDICTED`/synthetic.
- `project_prediction` folds a prediction back as a projection only — never as
  authoritative state.

Combined with `apply_update` rejecting `SIMULATED`, this guarantees the simulator
can never mutate the twin.

## 14. Event model additions

The state engine emits eight new typed events (see
[`docs/EVENT_MODEL.md`](EVENT_MODEL.md) and
[`backend/app/domain/enums.py`](../backend/app/domain/enums.py)):

`TELEMETRY_RECEIVED`, `STATE_UPDATED`, `STATE_TRANSITIONED`, `HEALTH_CHANGED`,
`FAULT_ACTIVATED`, `FAULT_RESOLVED`, `DEVIATION_DETECTED`, `SNAPSHOT_CREATED`.

Events remain typed, ordered, append-only, and persisted through the Phase 1 event
bus ([`backend/app/platform/events.py`](../backend/app/platform/events.py)); they
are the machine-readable trail the frontend-state-integrity rule requires
([`AGENTS.md`](../AGENTS.md) §8).

## 15. Persistence and migrations

Phase 2 adds five ORM tables to
[`backend/app/platform/orm.py`](../backend/app/platform/orm.py):

| Table | Purpose |
| --- | --- |
| `telemetry_quality` | per-sample quality verdicts (never silently dropped) |
| `twin_snapshots` | immutable, versioned twin snapshots |
| `twin_state_versions` | one row per authoritative twin state version |
| `twin_health_reports` | deterministic per-subsystem health reports |
| `twin_faults` | twin-tracked deterministic faults (terminal resolution) |

Alembic revision `a1c2d3e4f5a6_phase2_digital_twin` (`down_revision =
"e85b4ac4260e"`) creates these tables in `upgrade()` and drops them in reverse in
`downgrade()`, mirroring the ORM exactly and following the hand-written style of
the initial migration. It was verified by migrating a **fresh** SQLite database to
head (all 13 tables present) and removing the schema via `downgrade base`.

## 16. HTTP API extensions

[`backend/app/api/routers/twin.py`](../backend/app/api/routers/twin.py) (prefix
`/twin`) — a thin surface over the `TwinService`; it never invents state (the
frontend-state-integrity rule is upheld):

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/twin/{spacecraft_id}` | twin summary (version, mode, health, snapshot count) |
| GET | `/twin/{spacecraft_id}/state` | authoritative state |
| POST | `/twin/{spacecraft_id}/ingest` | ingest one telemetry packet → quality verdict (422 on invalid) |
| GET | `/twin/{spacecraft_id}/health` | per-subsystem health map |
| GET | `/twin/{spacecraft_id}/faults` | active faults |
| GET | `/twin/{spacecraft_id}/deviations` | detected deviations |
| GET | `/twin/{spacecraft_id}/snapshots` | immutable snapshot list |
| POST | `/twin/{spacecraft_id}/snapshots` | create a snapshot |
| POST | `/twin/{spacecraft_id}/replay` | deterministic reconstruction at a simulation time (404 if unknown) |

`TwinService` ([`backend/app/application/twin_service.py`](../backend/app/application/twin_service.py))
owns and drives the twins for the process and provides `default_twin` seeds.

## 17. Deterministic scenarios A–E

[`backend/app/application/twin_scenarios.py`](../backend/app/application/twin_scenarios.py)
defines five deterministic scenarios and a runner that returns a machine-readable
`TwinScenarioRun` (steps, final mode/version/health, fault types, deviation kinds,
snapshot count, event types; always `synthetic=True`):

| Name | Path | Expected outcome |
| --- | --- | --- |
| `twin_nominal` | two nominal ingests | `NOMINAL`, no faults, no deviations |
| `twin_battery` | low-battery ingest → recovery request → resolve | `SAFE`/`FAULT` + `LOW_BATTERY`, then explicit recovery; never autonomous |
| `twin_thermal` | nominal → over-temperature ingest | `SAFE`/`FAULT` + `THERMAL_OVERHEAT` + `TEMPERATURE_OUT_OF_RANGE` |
| `twin_comms` | nominal → derived link `DOWN` | `SAFE`/`FAULT` + `COMMUNICATION_LOSS` + `COMMS_UNAVAILABLE` |
| `twin_multi_fault` | low battery **and** over-temperature | `SAFE`/`FAULT` + `LOW_BATTERY` + `THERMAL_OVERHEAT` |

Every scenario is reproducible: identical inputs produce identical outcomes
(no wall-clock dependence; ULIDs wall-clock parts are excluded from comparisons).

## 18. Testing

- The full suite is **233 tests** and green; the Phase 1 **128 tests remain
  unchanged and passing** (no regression).
- Phase 2 adds:
  - [`backend/tests/test_twin.py`](../backend/tests/test_twin.py) — domain model,
    telemetry quality, state update engine, health/faults, transitions,
    snapshots/replay, differences/deviations, simulator isolation, engine pipeline.
  - [`backend/tests/test_twin_scenarios.py`](../backend/tests/test_twin_scenarios.py)
    — 19 tests: registry determinism, unknown-scenario error, and per-scenario
    assertions (including "recovery is never autonomous" and reproducibility across
    all five scenarios).
  - 11 twin API tests in [`backend/tests/test_api.py`](../backend/tests/test_api.py)
    (baseline summary, state, ingestion, quality gating, 422, health keys, fault
    activation → safe mode, deviations, snapshot/replay, positive-time validation).
- Tests use an in-memory SQLite database with dependency overrides, so no file
  database is touched.

## 19. Security and safety properties (verified)

- **Telemetry is never authority**: only `VALID` measurements are applied; all
  samples receive an explicit verdict.
- **No simulator write-through**: `apply_update` rejects `SIMULATED`; the simulator
  operates on clones and is tagged `PREDICTED`.
- **No autonomous recovery**: leaving `SAFE`/`FAULT` requires an explicit recovery
  request; the transition graph enforces it.
- **Terminal fault resolution**: resolved faults are not re-opened.
- **Immutability**: snapshots are immutable and replay is deterministic.
- **Determinism**: no wall-clock time is used in twin/health/fault/snapshot/replay
  logic; simulation time (`sim_time_s`) is the only temporal basis.
- **Traceability**: every important change emits a typed event.
- **No secrets, no fabricated data**: nothing is hard-coded; scenario outputs are
  explicitly synthetic.

## 20. Known limitations and deferred work

- Estimation is deterministic and model-based; there is no probabilistic filter or
  uncertainty propagation (deferred).
- The Phase 1 simulator remains lightweight and explicitly **not** flight-validated;
  Phase 2 only isolates it from the twin.
- Persistence of new twin tables is schema/ORM-complete and migration-verified, but
  the runtime twin service is in-process and does not yet write every snapshot or
  version to the database on each update (wiring deferred to a later phase, exactly
  as Phase 1 deferred execution-over-HTTP).
- No LLM, memory, RAG, Meta-Agent, dynamic team formation, frontend, or
  constellation features — deferred per the roadmap.

## 21. Definition of done — status

| Requirement (Phase 2 prompt) | Status |
| --- | --- |
| §1 Coherent evolving Digital Twin | ✅ |
| §2 Five state concepts with typed provenance | ✅ |
| §3 Twin model (orbit/attitude/power/thermal/comms/payload/health) | ✅ |
| §4 Typed provenance metadata on values | ✅ |
| §5 Telemetry ingestion service (schema→timestamp→quality→normalize→update→event) | ✅ |
| §6 Explicit telemetry quality (never silently discarded) | ✅ |
| §7 State update engine with update kinds | ✅ |
| §8 Transition model (NOMINAL/DEGRADED/SAFE/FAULT/RECOVERY, no autonomous recovery) | ✅ |
| §9 Deterministic per-subsystem health | ✅ |
| §10 Deterministic faults (5 types) | ✅ |
| §11 Twin/simulator separation (twin never mutated) | ✅ |
| §12 State difference engine | ✅ |
| §13 Deviation detection (6 kinds) | ✅ |
| §14 Wall-clock never basis of deterministic simulation | ✅ |
| §15 Target/environment model | ✅ (Phase 1 targets reuse) |
| §16 Immutable versioned snapshots | ✅ |
| §17 Deterministic replay | ✅ |
| §18 New event types (8) | ✅ |
| §19 Minimal FastAPI extensions | ✅ |
| §20 Extensive tests | ✅ |
| §21 Scenarios A–E | ✅ |
| §22 Research/experiment support | ✅ (`TwinScenarioRun`) |
| §23 Performance baseline | ✅ (see §22) |
| §24 Alembic migrations | ✅ |
| §25 Phase 1 tests remain green | ✅ |
| §26 No AI yet | ✅ |
| §27 docs/PHASE_2.md | ✅ (this document) |
| §30 Final validation (pytest ×3, ruff, alembic, harness, no regression) | ✅ |

## 22. Performance baseline

The twin pipeline is deterministic and does no I/O, so its cost is dominated by
Pydantic validation and copy-on-write cloning. The Phase 2 validation harness
([`backend/scripts/validate_phase2.py`](../backend/scripts/validate_phase2.py))
records a representative in-process baseline: **500 full ingests in ~0.54 s
(≈1.07 ms/packet)** on the development machine, where each ingest runs the entire
pipeline (validation → quality assessment → copy-on-write update → health →
faults → transition → snapshot). Scenario runs complete in well under a second.
This is more than sufficient for the research-loop workloads, and no premature
optimization was applied ([`AGENTS.md`](../AGENTS.md) §2.20).
