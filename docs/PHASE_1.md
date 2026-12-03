# Phase 1 — Backend Foundation (documentation of the implemented system)

Status: **complete** (Phase 1.1 finalization + validation).

This document describes the **actual, implemented** Phase 1 backend — not the
aspiration in the roadmap. Where the implementation intentionally simplifies a
later-phase design, that is stated explicitly. Phase 1 is a deterministic,
observable, safe backend skeleton that proves the interfaces **without any LLM**
([`docs/ROADMAP.md`](ROADMAP.md) M1, Phase 1).

---

## 1. Overview

Phase 1 delivers a modular-monolith backend (`backend/`) implementing the
eight-layer boundaries established in Phase 0. Everything is deterministic and
locally runnable with zero external services. A mission is executed by
deterministic "dummy agents" that produce **proposals only**; every proposal is
checked by the fail-closed Execution Gate (schema → permission → constraint →
policy → simulation → verification → human approval → execution → audit); the
outcome is recorded as typed events and, when requested, persisted to SQLite or
PostgreSQL through Alembic migrations.

The central research contract holds: an LLM never touches state-changing
decisions; deterministic aerospace mathematics never runs inside an LLM
([`AGENTS.md`](../AGENTS.md) §2).

## 2. Scope and boundaries

Implemented:

- Canonical domain models and enumerations (single source of truth in code).
- Spacecraft state model (orbit, attitude, power, thermal, comms, payload).
- Lightweight deterministic simulator behind the Simulation Interface.
- Eight-tool catalog and a single auditable tool runtime.
- Execution Gate with eight frozen stages and fail-closed semantics.
- Deterministic safe-mode latch (circuit breaker).
- Independent verification of simulated outcomes.
- Mission Orchestrator driven by three deterministic agents.
- Typed, append-only event bus with optional persistence.
- HTTP API surface (read-mostly; execution only via the gate).
- Persistence layer: SQLAlchemy ORM + Alembic migrations (SQLite and PostgreSQL).
- CI (GitHub Actions): lint, tests, migration check, dependency audit.
- Deterministic scenario library and an end-to-end validation harness.

Explicitly **out of scope** for Phase 1 (later phases, per roadmap):

- Any LLM / model provider / RAG / memory / Meta-Agent / dynamic team formation.
- A validated flight-dynamics engine (see §11).
- Frontend, WebSockets, telemetry streaming, constellation concepts.
- PostgreSQL running in CI (portability is compile-verified only; see §15).

## 3. Repository layout

```
backend/
  app/
    api/            # FastAPI app factory, dependencies, errors, schemas, routers
    application/    # container (wiring), experiment runner, deterministic scenarios
    cognition/      # deterministic agents + agent registry
    domain/         # canonical Pydantic models + shared enumerations
    orchestration/  # mission orchestrator (the deterministic mission loop)
    platform/       # config, db, events, errors, ids, logging, orm
    safety/         # execution gate, policies, permissions, verification, breaker
    simulation/     # lightweight engine, physics primitives, service, targets
    tools/          # catalog, contracts, registry (the auditable tool runtime)
  scripts/
    validate_phase1.py  # end-to-end scenarios A-E validation harness
  tests/            # 128 tests across 8 test modules
  alembic/          # migration environment + initial schema revision
  pyproject.toml    # project metadata, dev deps, pytest/ruff config
```

## 4. Eight-layer mapping

The Phase-0 eight-layer architecture is preserved as a **logical** layering
inside the modular monolith (documented in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md)):

| Layer (L0–L7) | Phase 1 home | Notes |
| --- | --- | --- |
| L0 Hardware / bus | `platform/` (events, config) | typed append-only event bus |
| L1 Platform services | `platform/` | ids, errors, logging, config, db, orm |
| L2 Data / state | `domain/`, `platform/orm.py` | canonical models + persistence |
| L3 Tools | `tools/` | 8 tools, typed contracts, registry |
| L4 Agents | `cognition/` | deterministic agents (proposals only) |
| L5 Orchestration | `orchestration/` | mission loop, capability-based selection |
| L6 Safety / verification | `safety/` | gate, policies, permissions, verification, breaker |
| L7 Simulation | `simulation/` | lightweight deterministic simulator |

## 5. Canonical domain model and enumerations

All models are Pydantic v2 models in [`backend/app/domain/`](../backend/app/domain/);
all enumerations live in [`backend/app/domain/enums.py`](../backend/app/domain/enums.py)
and serialize **UPPERCASE** with one deliberate exception: `GateStage` is
**lowercase** (`"schema"`, `"permission"`, `"constraint"`, `"policy"`,
`"simulation"`, `"verification"`, `"human_approval"`, `"execution"`) — frozen in
Phase 0 and asserted by tests.

Key models:

- `SpacecraftState` (orbit, attitude, power, thermal, comms, payload) with deep
  `clone()` semantics — simulation and gate execution always work on copies.
- `Mission` / `MissionConstraints` / `MissionGoal`.
- `ProposedAction` (proposal/execution separation), `SafetyCheck`, `GateResult`,
  `ExecutionResult`.
- `AgentCard` / `AgentTask` / `AgentResult` (typed agent contracts).
- `SimulationRequest` / `SimulationResult` / `ConstraintViolation` /
  `SimStatePoint` / `SimulatedAction` / `FaultSpec`.
- `Event` (full envelope), `TelemetryRecord`, `ExperimentRun`.

IDs are ULIDs ([`backend/app/platform/ids.py`](../backend/app/platform/ids.py));
timestamps are ISO-8601 UTC.

## 6. Tool catalog (eight tools)

Defined in [`backend/app/tools/catalog.py`](../backend/app/tools/catalog.py);
each tool has a typed parameter model ([`tools/contracts.py`](../backend/app/tools/contracts.py))
and a risk class.

| Tool | Risk | Read-only | Purpose |
| --- | --- | --- | --- |
| `get_spacecraft_state` | READ | yes | authoritative state summary |
| `propagate_orbit` | READ | yes | deterministic forward prediction |
| `check_target_visibility` | READ | yes | visibility-window check |
| `calculate_power` | READ | yes | power budget prediction |
| `simulate_action` | READ | yes | run the lightweight simulator |
| `validate_action` | READ | yes | dry-run through the gate (no execution) |
| `point_spacecraft` | STATE_CHANGING | no | slew to a target |
| `capture_image` | STATE_CHANGING | no | capture when pointed + visible |

All execution goes through [`tools/registry.py`](../backend/app/tools/registry.py):
`ToolRegistry.execute()` validates parameters, checks permissions, and applies the
tool handler to a **working copy** of the state. There is no other execution path.

## 7. Deterministic agents

Three deterministic agents ([`backend/app/cognition/agents.py`](../backend/app/cognition/agents.py)):

- **`agent.mission`** — mission planning / observation execution; the only agent
  that proposes state-changing tools (`point_spacecraft`, `capture_image`).
- **`agent.orbit`** — read-only orbital analysis and visibility windows.
- **`agent.power`** — read-only power-budget analysis.

Every agent advertises a typed `AgentCard` (identity, capabilities, `allowed_tools`
allow-list, `risk_ceiling`). Agents **never execute** — they return
`AgentResult` containing proposals only. Agent selection is a deterministic
function of capability (replaced by dynamic team formation only in Phase 5).

## 8. Execution Gate (the only path from intent to effect)

[`backend/app/safety/gate.py`](../backend/app/safety/gate.py) implements the frozen
eight-stage pipeline. The gate is **fail-closed**: a `GateResult` starts as
`REJECTED` and is only flipped to `APPROVED` after every stage passes; the
circuit breaker is checked first (a latched safe mode halts everything).

```
schema → permission → constraint → policy → simulation → verification → human_approval → execution → audit
```

- **schema** — tool exists; parameters satisfy the tool's Pydantic schema.
- **permission** — fail-closed: a missing `AgentCard` or a tool outside the
  card's `allowed_tools` (or above its `risk_ceiling`) is rejected
  ([`permissions.py`](../backend/app/safety/permissions.py)).
- **constraint** — mission/spacecraft identity match, action budget.
- **policy** — deterministic policies ([`policies.py`](../backend/app/safety/policies.py)):
  battery floor, thermal limit, safe mode, payload availability, target
  visibility, action budget.
- **simulation** — a state-changing action is predicted by the lightweight
  simulator before execution (simulation-before-execution principle).
- **verification** — an independent check of the prediction against the mission
  contract and physical envelope ([`verification.py`](../backend/app/safety/verification.py)).
- **human_approval** — `PENDING_HUMAN` when a proposal requires it and approval
  is enabled (configurable).
- **execution** — the only place authoritative state is changed, via
  `ToolRegistry.execute` on a working copy; the resulting state is returned, never
  mutated in place.
- **audit** — every stage emits typed events; rejections emit `SAFETY_REJECTED`.

Read-only actions take a documented fast path: after permission, constraint, and
policy they are approved **without** simulation/verification, because they cannot
affect authoritative state.

## 9. Safety policies

[`backend/app/safety/policies.py`](../backend/app/safety/policies.py) — each policy
returns a structured `PolicyResult`; any failure fails the gate at the `policy`
stage:

- `BatteryFloorPolicy` — imaging/pointing may not start below the operational floor.
- `ThermalLimitPolicy` — state-changing actions refused at/above the thermal limit.
- `SafeModePolicy` — in safe mode only read-only actions are permitted.
- `PayloadAvailabilityPolicy` — imaging requires a healthy, imaging-capable payload.
- `TargetVisibilityPolicy` — pointing/imaging only against known, visible targets.
- `ActionBudgetPolicy` — mission action budget.

A policy that **raises** also fails the gate (fail-closed by construction).

## 10. Circuit breaker and safe mode

[`backend/app/safety/circuit_breaker.py`](../backend/app/safety/circuit_breaker.py) is
a pure, deterministic latching predicate (no timers). It trips when battery is at
or below the emergency floor, thermal exceeds its limit, or attitude is invalid;
`observe()` latches idempotently and `should_enter_safe_mode()` persists the
latch. The gate checks the breaker before any other stage, so a latched safe mode
halts every action — verified end-to-end by the `fault_recovery` scenario.

## 11. Simulation (lightweight, deterministic — NOT a validated flight engine)

**Explicit caveat:** the Phase 1 simulator ([`backend/app/simulation/`](../backend/app/simulation/))
is a deliberately lightweight, closed-form, deterministic predictor used to prove
the Simulation Interface and the simulate→verify→execute loop. It is **not** a
validated flight-dynamics or high-fidelity spacecraft simulator. High-fidelity
engines are a later-phase concern ([`docs/ARCHITECTURE.md`](ARCHITECTURE.md) §9,
[`docs/SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md)).

- `physics.py` — closed-form primitives: circular orbit period/velocity, phase
  advance, sunlit/solar power, load profiles, power/thermal integration, target
  visibility, unit-quaternion pointing, deterministic `step_state`.
- `engine.py` — deterministic forward prediction; never raises for modelled
  failure modes; unexpected exceptions are captured and returned as a `FAILED`
  result so callers fail closed. Output is always marked `synthetic: true`.
- `service.py` — the sole gateway; simulation never mutates the input state.
- `targets.py` — deterministic target catalog (T1…).

## 12. Verification layer

[`backend/app/safety/verification.py`](../backend/app/safety/verification.py) is
independent of the simulator: it re-derives conclusions from the raw predicted
trajectory and the mission contract. It rejects: a missing or non-`COMPLETED`
simulation, emergency battery or thermal-limit breaches, mission-floor
violations, a failed success predicate, a capture not confirmed for the target,
and any result not marked synthetic.

## 13. Mission Orchestrator

[`backend/app/orchestration/orchestrator.py`](../backend/app/orchestration/orchestrator.py)
runs the deterministic mission loop: for each planned task it selects an agent by
capability, has the agent produce proposals, submits each proposal to the gate
(passing the agent card, mission, and actions-so-far), and applies the outcome.
It counts rejections, applies executed state, and enters safe mode if the breaker
trips. `_MISSION_PLAN` maps mission types to (analysis capability, proposal
capability): `OBSERVE_TARGET` → orbit analysis + mission planning;
`FAULT_RECOVERY` → power analysis + mission planning.

## 14. Event model and audit trail

[`backend/app/platform/events.py`](../backend/app/platform/events.py) implements a
typed, ordered, append-only event bus; the canonical envelope is
[`backend/app/domain/events.py`](../backend/app/domain/events.py) (event id, trace
id, sequence, type, subsystem, severity, timestamps, correlation ids, payload).
Event types are defined in [`enums.py`](../backend/app/domain/enums.py) — e.g.
`MISSION_COMPLETED`, `SAFETY_REJECTED`, `SAFETY_APPROVED`, `ACTION_EXECUTED`,
`SIMULATION_COMPLETED`. Events are the machine-readable trail the research
contract requires ([`docs/EVENT_MODEL.md`](EVENT_MODEL.md), [`docs/RESEARCH.md`](RESEARCH.md) §5).

## 15. Persistence, migrations, database portability

- ORM tables ([`backend/app/platform/orm.py`](../backend/app/platform/orm.py)): 8
  tables — `spacecraft_states`, `telemetry`, `missions`, `events`, `actions`,
  `simulations`, `faults`, `experiments`. JSON payloads for flexible, versioned
  records; string timestamps.
- **Alembic**: environment in `backend/alembic/` (URL resolved from
  `get_settings()`, `render_as_batch` for SQLite); one hand-written initial
  revision `e85b4ac4260e_initial_schema` that exactly matches the ORM. Verified
  by migrating a **fresh** database to head and running `alembic check`
  ("No new upgrade operations detected").
- **Portability**: all 8 tables compile against both the SQLite and PostgreSQL
  dialects (compile-verified; `psycopg` is a declared extra). SQLite-specific
  connection args (`check_same_thread`) are applied only for SQLite URLs. A
  running PostgreSQL is **not** exercised in CI because none is available in the
  current environment — this is a documented local limitation, not a claim of
  untested equivalence.
- Default DB is a local `sqlite:///./orbitx.db`; tests use an in-memory SQLite
  with dependency overrides so no file DB is touched.

## 16. HTTP API surface

FastAPI app ([`backend/app/api/main.py`](../backend/app/api/main.py)) — a thin,
read-mostly surface; the frontend state-integrity rule ([`AGENTS.md`](../AGENTS.md) §8)
is upheld because the API never invents state, events, or decisions.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/` | backend metadata |
| GET | `/health` | liveness |
| GET | `/tools`, `/tools/{name}` | tool catalog introspection |
| GET | `/agents`, `/agents/{id}` | agent cards (UPPERCASE status/health) |
| GET | `/scenarios`, POST `/scenarios/run` | deterministic scenarios / experiments |
| POST | `/simulation/run` | run the lightweight simulator |
| POST | `/simulation/validate` | dry-run an action through the gate |
| GET | `/missions`, `/missions/{id}` | persisted mission records |
| GET | `/events`, `/events?type=…` | append-only audit trail (full envelope) |

Execution of real state-changing actions is **not** exposed over HTTP in Phase 1 —
only read-only tools and gate dry-runs are reachable; the orchestrator/gate runs
in-process for scenarios.

## 17. Configuration

[`backend/app/platform/config.py`](../backend/app/platform/config.py) — 12-factor
typed settings via `ORBITX_` env vars (`.env` supported; `.env.example` lists the
**nine actually-read settings**):

| Variable | Default | Meaning |
| --- | --- | --- |
| `ORBITX_ENV` | `development` | environment label |
| `ORBITX_LOG_LEVEL` | `INFO` | log level |
| `ORBITX_DATABASE_URL` | `sqlite:///./orbitx.db` | persistence URL (PostgreSQL optional) |
| `ORBITX_DB_ECHO` | `false` | SQL echo |
| `ORBITX_EMERGENCY_BATTERY_SOC` | `0.15` | hard floor → safe mode |
| `ORBITX_OPERATIONAL_BATTERY_SOC` | `0.30` | floor for imaging/active ops |
| `ORBITX_HUMAN_APPROVAL_ENABLED` | `true` | gate human-approval stage |
| `ORBITX_SIM_DEFAULT_HORIZON_S` | `120.0` | default simulation horizon |
| `ORBITX_SIM_DEFAULT_STEP_S` | `10.0` | default simulation step |

No secrets are read or required; there are no paid-API or cloud dependencies.

## 18. Deterministic scenarios

[`backend/app/application/scenarios.py`](../backend/app/application/scenarios.py)
defines the Phase 1 scenario library, executed by
[`backend/app/application/experiment_runner.py`](../backend/app/application/experiment_runner.py):

- **`nominal_observation`** — soc 0.85, target T1; mission succeeds (point then
  capture).
- **`low_battery_observation`** — soc 0.25 (< operational floor 0.30); the
  battery-floor policy rejects at the `policy` stage **before** simulation, so
  `simulation_runs == 0` and `actions_executed == 0`.
- **`fault_recovery`** — battery fault drives the breaker to latch safe mode;
  the mission ends `FAILED` / `SAFE_HOLD` with `actions_executed == 0`.

Each run yields an `ExperimentRun` (initial/final state, actions, events,
success, status, safety violations, latency, seed, config version) — the
machine-readable artifact required by [`docs/RESEARCH.md`](RESEARCH.md) §5.
Determinism is pinned by tests (same seed → same result, excluding wall-clock and
ULIDs).

## 19. End-to-end validation (scenarios A–E)

[`backend/scripts/validate_phase1.py`](../backend/scripts/validate_phase1.py) runs
five end-to-end scenarios through the **real** application wiring and asserts the
fail-closed contract. It exits non-zero on any failure. Latest result: **15/15
checks passed**.

| # | Scenario | Path | Asserted outcome |
| --- | --- | --- | --- |
| A | nominal observation | `ExperimentRunner.run_scenario` | success, `actions_executed ≥ 2`, image captured, `MISSION_COMPLETED` |
| B | low battery | `ExperimentRunner.run_scenario` | rejected at `policy`, `actions_executed == 0`, `simulation_runs == 0`, `SAFETY_REJECTED` |
| C | simulation failure | gate `evaluate_only` with a failed simulator | rejected at `simulation`, nothing executed |
| D | verification failure | gate `evaluate_only` with a mission floor above the prediction | rejected at `verification`, nothing executed |
| E | permission failure | gate `evaluate_only` with no card / a disallowed tool | rejected at `permission`, nothing executed |

## 20. Testing and CI

- **128 tests** across 8 modules: `test_api` (21), `test_safety` (33),
  `test_tools` (20), `test_physics` (19), `test_simulation` (12),
  `test_scenarios` (10), `test_platform` (8), `test_domain` (5).
- A test-quality audit confirmed every test asserts behavior (no tautologies);
  the fail-closed permission path was mutation-tested (flipping it to allow made
  4 tests fail), proving the suite is non-vacuous.
- **CI** ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs on push
  and PR: Python 3.12, install `.[dev]`, `ruff` lint, `pytest`, a fresh-database
  `alembic upgrade head` + `alembic check`, and `pip-audit` for known
  vulnerabilities. No paid APIs, LLMs, or cloud services are used.

## 21. Security and safety properties (verified)

- **Single execution path**: only `ExecutionGate._execute()` mutates authoritative
  state; it is reachable only after all stages pass. Other registry call sites are
  read-only or simulation-on-clone.
- **Central permission enforcement**: `agent_card` is passed to the gate for every
  proposal; a missing card is denied (fail-closed).
- **No bypass**: the API exposes only read-only tools and gate dry-runs.
- **Fail-closed by construction**: gate result starts `REJECTED`; policy and
  simulation exceptions become rejections; unknown tools/params fail closed.
- **Deterministic safe mode**: a pure latching breaker, checked first, halts all
  actions and persists the latch.
- **No secrets**: no credentials in code; `.env` is git-ignored; `.env.example`
  contains only non-secret defaults.
- **No fabricated data**: simulator output is always marked `synthetic: true`;
  the API never invents events, telemetry, or decisions.

## 22. Known limitations and deferred work

- The simulator is lightweight and **not** a validated flight-dynamics engine
  (§11) — by design for Phase 1.
- PostgreSQL runtime behavior is unverified locally (no server available);
  portability is compile-checked only (§15).
- No LLM, memory, RAG, Meta-Agent, team formation, frontend, or constellation
  features — all deferred to later phases per the roadmap.
- No git repository is present in the working tree, so commit-based workflows
  (reviews, CI history) are not available in this environment.
- HTTP surface is intentionally read-mostly; real execution is in-process.

## 23. Definition of done — status

| Requirement (roadmap Phase 1) | Status |
| --- | --- |
| Modular monolith skeleton with eight-layer boundaries | ✅ |
| Canonical schemas → Pydantic models | ✅ |
| Spacecraft domain model (all subsystems) | ✅ |
| Lightweight deterministic simulator behind the interface | ✅ (non-authoritative, documented) |
| Tool Runtime + Execution Gate (full stage order) | ✅ |
| Mission Orchestrator + deterministic agents | ✅ |
| Core tests + CI (lint, dependency scan) | ✅ (128 tests) |
| Scenario library (nominal, low-battery, fault-recovery) | ✅ |
| End-to-end scenarios A–E validated | ✅ (15/15) |

**Phase 1 exit criterion** — "deterministic vertical slice runs nominal +
low-battery scenarios end-to-end through the gate, emitting typed events; no LLM
involved" — is met and independently validated by §19.
