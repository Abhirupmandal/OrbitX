# ORBIT-X Architecture

Status: **Phase 0 — Design only. No implementation exists.**
Precedence: this document is subordinate to [`SAFETY.md`](SAFETY.md) and [`SECURITY.md`](SECURITY.md).

---

## 1. Purpose and system boundary

ORBIT-X is a research platform for testing one hypothesis (see [`RESEARCH.md`](RESEARCH.md)).
The architecture exists to make that hypothesis **testable, measurable, reproducible, and safe**.

### 1.1 In scope

- A simulated spacecraft (and later a constellation) with orbit, attitude, power, thermal,
  communications, and payload subsystems.
- A self-organizing multi-agent layer that reasons, plans, forms teams, and proposes actions.
- Deterministic physical mathematics and simulation behind a clean interface.
- A safety layer that every state-changing path must traverse.
- An event-driven backbone, observability/tracing, and an experiment/evaluation harness.
- A mission-control frontend that renders **real** backend state.

### 1.2 Out of scope (explicit non-goals)

- **No flight software.** ORBIT-X never commands real spacecraft in the research milestones
  (M0–M5; phases 0–18). There is no real-vehicle interface anywhere in scope.
- **No LLM computes physics.** Deterministic math is deterministic software only.
- **No unbounded autonomy.** There is always a safety gate and, where thresholds require it,
  a human in the loop.
- **No premature microservices.** Start as a modular monolith; extract later only with evidence.
- **No cloud dependency for core function.** Local-first; cloud is optional and never required.

### 1.3 Trust boundaries

```
┌──────────────────────────────────────────────────────────────────────────┐
│ UNTRUSTED / SEMI-TRUSTED                                                 │
│  · External documents (RAG corpora, web, papers)  → data, never commands  │
│  · External model APIs (optional)                                        │
│  · Operator input (authenticated but still validated)                    │
└───────────────▲──────────────────────────────────────────┬───────────────┘
                │ treated as DATA                          │ validated input
┌───────────────┴──────────────────────────────────────────▼───────────────┐
│ ORBIT-X CONTROL PLANE (agent reasoning)                                  │
│  Meta-Agent · Team Formation · Agents · Planner · Model Router           │
│  May PROPOSE actions. May never EXECUTE them directly.                   │
└──────────────────────────────────┬───────────────────────────────────────┘
                                   │ ProposedAction (structured, typed)
┌──────────────────────────────────▼───────────────────────────────────────┐
│ ORBIT-X TRUSTED PLANE (deterministic Python, no LLM in the decision loop)│
│  Validation → Permission → Safety Policy → Simulation → Verification     │
│  → Execution Gate → Simulator Actuator → Observed State                  │
└──────────────────────────────────────────────────────────────────────────┘
```

The single most important architectural invariant: **the control plane can only produce
*proposals*; only the trusted plane can produce *effects*.**

---

## 2. Layered architecture

ORBIT-X is organized into **eight layers**, numbered L0–L7. All eight are retained; none are
merged for convenience.

```
┌───────────────────────────────────────────────────────────────────────────┐
│ L7  PRESENTATION        Next.js mission-control frontend                  │
│     consumes REST (state) + WebSocket (events) — read-mostly              │
├───────────────────────────────────────────────────────────────────────────┤
│ L6  APPLICATION/API     FastAPI routers, WebSocket hub, authn/authz       │
├───────────────────────────────────────────────────────────────────────────┤
│ L5  ORCHESTRATION       Meta-Agent, Team Formation Engine, Task Planner,  │
│                         Agent Runtime, Critic/Verification                │
├───────────────────────────────────────────────────────────────────────────┤
│ L4  COGNITION           Agents (LLM-backed), Memory, RAG, Model Router,   │
│                         Tool Runtime (proposal side)                      │
├───────────────────────────────────────────────────────────────────────────┤
│ L3  SAFETY & EXECUTION  Execution Gate: validation, permission, policy,   │
│                         simulation, verification, human approval, audit   │
├───────────────────────────────────────────────────────────────────────────┤
│ L2  DOMAIN              Spacecraft, Subsystem, Orbit, Attitude, Power,    │
│                         Thermal, Comms, Payload, Fault, Telemetry         │
├───────────────────────────────────────────────────────────────────────────┤
│ L1  SIMULATION          Simulator Interface (lightweight deterministic    │
│                         simulator now; Basilisk/Orekit adapters later)    │
├───────────────────────────────────────────────────────────────────────────┤
│ L0  PLATFORM            Event bus, persistence (PostgreSQL), config,      │
│                         clock, IDs, logging/tracing                       │
└───────────────────────────────────────────────────────────────────────────┘
```

Dependency rule: **lower layers never import higher layers.** L4 (agents) may not import L3
internals — it emits proposals that L3 consumes. L1 never imports L3/L4/L5.

---

## 3. Subsystems

Each subsystem below is a bounded domain module in the backend. Names are stable identifiers
used across docs.

### 3.1 Meta-Agent
Analyzes mission goals and spacecraft state, determines required **capabilities** (not agents),
emits a Team Formation Request, monitors mission-level progress, and triggers replanning.
It never executes commands. Full contract: [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md#meta-agent-contract).

### 3.2 Team Formation Engine (TFE)
Deterministically maps a required capability set → an agent roster, honoring availability,
permissions, resource budget, and de-duplication rules. Uses an open **Agent Capability
Registry** (see [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md#capability-registry)). Deterministic
mapping is required so that team formation is reproducible and auditable; the Meta-Agent
proposes the capability set, the TFE resolves it to concrete agents.

### 3.3 Agent Runtime
Executes agent tasks with lifecycle management: activation, scheduling (sync/async/parallel),
handoff, cancellation, timeout, retry, and structured result collection. Enforces that agent
outputs conform to schemas before they enter the pipeline.

### 3.4 Task Planner
Decomposes mission goals into an ordered/partially-ordered task graph with dependencies,
estimated cost, and success criteria. Produces plans as data (not prose).

### 3.5 Tool Runtime
The only sanctioned way agents touch state. Holds the tool registry, validates tool call
arguments against schemas, enforces tool permissions, and **routes all state-changing tool
calls to the Execution Gate**. Read-only tools may execute directly inside the trusted plane.

### 3.6 Memory System
Four-tier memory (short-term, episodic, semantic, procedural). Agents have explicit memory
access scopes. See [`ARCHITECTURE.md` §10](#10-memory-architecture-summary) and the schema
sketches in [`DATA_MODEL.md`](DATA_MODEL.md).

### 3.7 RAG / Knowledge System
Retrieval over curated, license-checked corpora with provenance preserved per chunk. Untrusted
retrieved text is data, never instructions (prompt-injection defense, see [`SECURITY.md`](SECURITY.md)).

### 3.8 Simulation Interface
Abstract boundary for what-if queries and action simulation without touching real state.
See [`SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md).

### 3.9 Telemetry System
Ingests, timestamps, validates, and persists telemetry frames. Provides current-state snapshots
and historical windows. Marks data provenance (`SIMULATED` vs `REAL`) — a **required** field.

### 3.10 Event System
Append-only, ordered event stream backing observability and frontend streaming. See
[`EVENT_MODEL.md`](EVENT_MODEL.md).

### 3.11 Safety Layer
The execution gate pipeline. See [`SAFETY.md`](SAFETY.md).

### 3.12 Verification Layer
Independent checks that a proposed action is well-formed, consistent with the plan, and that
its simulated outcome meets stated success criteria. Distinct from the Safety Layer: **safety
asks "is this allowed?", verification asks "is this correct and effective?"**. Both must pass.

### 3.13 Execution Layer
Applies approved actions to the simulator's actuator interface, then reads back observed state.
Emits execution events and audit records.

### 3.14 Experiment / Evaluation System
Runs scenarios across baselines A–H under a fixed seed, collects metrics, and emits reproducible
run metadata. See [`RESEARCH.md`](RESEARCH.md).

### 3.15 Observability / Tracing
A distributed-trace model where one mission run = one trace, one agent task = one span, one
tool call = one child span. Feeds both the frontend and the experiment harness.

### 3.16 Mission-Control Frontend
First-class, information-dense visualization of real state. See [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md).

---

## 4. Control flow: the canonical mission loop

```
MissionGoal ──► Meta-Agent
                  │  (analyze goals + spacecraft state)
                  ▼
          CapabilityRequirementSet
                  │
                  ▼
          Team Formation Engine ──► AgentRoster (activated)
                  │
                  ▼
             Task Planner ──► TaskGraph
                  │
        ┌─────────┴──────────┐
        ▼                    ▼        (agents run, possibly in parallel)
   Agent(s) ──► AgentResult   Agent(s) ──► AgentResult
        │                    │
        └─────────┬──────────┘
                  ▼
            Critic / Verifier  ◄── may request more info / re-plan
                  │  (structured ProposedAction or critique)
                  ▼
        ══════ EXECUTION GATE (trusted plane) ══════
          Schema → Permission → Constraints → Safety Policy
              → Simulation → Verification → (Human?) → Execute
                  │
      ┌───────────┴────────────┐
      ▼                        ▼
  COMMAND_EXECUTED        SAFETY_REJECTED / PLAN_REJECTED
      │                        │
      ▼                        ▼
  Observed state          REPLAN_TRIGGERED ──► (back to Meta-Agent)
      │
      ▼
  Reflection ──► Memory write ──► next decision
```

### 4.1 Trigger of self-organization (the core research mechanic)

A `TELEMETRY_UPDATED` event may cross a monitored threshold and produce `ANOMALY_DETECTED`.
The Meta-Agent then re-runs requirement analysis. If the required capability set changes, the
TFE emits agent activations (`AGENT_ACTIVATED`) and deactivations (`AGENT_DEACTIVATED`). This
**team reformation under changing conditions** is the behavior the research measures.

### 4.2 V0.1 vertical slice (documented, not implemented)

Mission: *"Observe a target and return the spacecraft safely to nominal operation."*
Initial crew: Mission, Orbit, Power agents. Fault: battery trends below operational threshold,
requiring the Meta-Agent to pull in additional capabilities (e.g., Fault Diagnosis, Recovery,
Safety, Simulation, Critic). Interfaces enabling this are specified in this document,
[`SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md), [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md),
and [`DATA_MODEL.md`](DATA_MODEL.md). No code is written in Phase 0.

---

## 5. Concurrency model

- **Single-writer discipline for spacecraft state.** Only the Execution Layer mutates
  authoritative state; simulations operate on copies.
- **asyncio** for I/O concurrency (model calls, telemetry, WebSocket fan-out).
- **CPU-bound deterministic work** (propagation, physics) runs in worker processes/threads to
  avoid blocking the event loop; the interface is async at the boundary.
- **Agent parallelism** is explicit (task graph fan-out), bounded by a resource budget
  (max concurrent model calls, VRAM/RAM guard).
- **Simulation isolation:** each simulation runs against an immutable state snapshot and
  returns a new predicted state; it can never mutate live state.

---

## 6. State ownership matrix

| State | Owner (single writer) | Readers |
| --- | --- | --- |
| Spacecraft authoritative state | Execution Layer | All (read-only snapshots) |
| Predicted/simulated state | Simulation Service | Agents, Verifier |
| Mission state machine | Mission Orchestrator | All |
| Agent roster | Team Formation Engine | Orchestrator, Frontend |
| Tasks/plan | Task Planner | Agents, Orchestrator |
| Memory tiers | Memory System | Scoped per agent |
| Events / audit log | Event System (append-only) | All (read), nobody (write outside ES) |
| Experiment runs | Experiment Harness | Research tooling |

---

## 7. Persistence

- **PostgreSQL** — canonical store: missions, spacecraft snapshots, telemetry windows,
  events, plans, actions, safety checks, experiment runs. Chosen for relational integrity,
  JSONB for semi-structured payloads, and future `pgvector` for semantic memory.
- **Redis** — *optional and conditional*. Only justified for ephemeral pub/sub fan-out,
  short-lived locks, and hot state caching **if** measured need appears. Not a source of truth.
  See rationale in [`TECHNOLOGY_DECISIONS.md`](TECHNOLOGY_DECISIONS.md#redis).
- **Object/file store** — experiment artifacts (configs, metric dumps) on local disk; no cloud
  requirement.

All timestamps ISO-8601 UTC. All physical quantities SI. See [`DATA_MODEL.md`](DATA_MODEL.md).

---

## 8. Configuration

- Environment-based config, 12-factor style, validated at startup with typed settings.
- Secrets only via environment / `.env` (git-ignored); `.env.example` documents keys.
- Every experiment records the **fully resolved configuration** and its version hash
  (see [`RESEARCH.md`](RESEARCH.md#reproducibility-requirements)).

---

## 9. Simulation strategy — lightweight simulator vs high-fidelity engines

ORBIT-X will **not** implement a custom, scientifically authoritative orbital mechanics engine
from scratch. Deterministic physics is delegated to software; only *which* software depends on
the required fidelity. There are two distinct tiers, and they must never be conflated:

### 9.1 Lightweight deterministic simulator (needed in Phase 1)

Purpose and honest description:

- Exists to support **agent, orchestration, safety, and testing development** — it is
  development infrastructure, not a physics authority.
- Models **simplified spacecraft state transitions** (e.g., coarse orbit propagation, first-order
  power budget, lumped thermal model, simple comms/attitude geometry).
- Is **deterministic**: same inputs/seed ⇒ same outputs (see
  [`SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md) §6).
- Is explicitly **NOT** a scientifically authoritative orbital mechanics engine and **must not
  be presented as high-fidelity physics**. All its outputs are `synthetic: true`.
- Is sufficient to exercise the Execution Gate, event model, team formation, and scenario tests.

### 9.2 High-fidelity simulation (future)

Used when higher physical fidelity is required (validation-tier runs, research confirmation):

- **Basilisk** (astro/simulation, ISC license) — full dynamics/simulation adapter.
- **Orekit** (Java, Apache-2.0) — high-precision orbit determination/propagation adapter;
  JVM integration cost must be evaluated.

### 9.3 Unified structure

Both tiers implement the **same** [`SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md)
contract, so the AI layer is unaffected by which engine is behind it:

```
ORBIT-X Simulation Interface
    ├── Lightweight deterministic simulator      # Phase 1 (development infrastructure)
    ├── Basilisk adapter (future)                # high-fidelity
    └── Orekit adapter (future)                  # high-fidelity
```

No integration occurs in Phase 0/0.1. The interface is the contract; adapters are
implementation. Choosing a *high-fidelity* engine does not weaken the rule against
*hand-rolling* orbital mechanics — both keep deterministic math out of the LLM and out of
bespoke, unvalidated code.

---

## 10. Memory architecture (summary)

| Tier | Contents | Lifetime | Backed by |
| --- | --- | --- | --- |
| Short-term | Current mission working context, recent observations | Mission-scoped | In-process + events |
| Episodic | Ordered record of what happened (decisions, actions, outcomes) | Durable | PostgreSQL |
| Semantic | Distilled facts/knowledge, RAG index | Durable | PostgreSQL + pgvector |
| Procedural | Learned strategies, recovery playbooks, prompts/skills | Durable, versioned | PostgreSQL (versioned artifacts) |

Agents declare `memory_access` scopes; the Memory System enforces read/write boundaries.
Writes that influence future decisions must be traceable to the episode that produced them.

---

## 11. Failure handling philosophy

- **Fail closed, not open.** If safety, simulation, or verification is unavailable, state-changing
  actions do not execute; the system enters safe mode and emits `SAFETY_REJECTED`.
- **Every failure is an event.** Faults, timeouts, model errors, and rejected actions emit typed
  events and are traceable.
- **Bounded autonomy.** Retry/timeout/replan budgets are explicit and finite.
- **Degrade gracefully.** Loss of a model provider degrades reasoning quality, never safety.

---

## 12. Architectural invariants (must hold in every phase)

1. No LLM or agent directly mutates spacecraft state.
2. Every state-changing action traverses the full Execution Gate pipeline.
3. Deterministic math is never performed by an LLM.
4. Simulation operates on copies; it cannot mutate authoritative state.
5. Simulation is never the authoritative state.
6. Every major decision emits at least one event and one audit/trace record.
7. Synthetic vs real data provenance is always recorded and surfaced.
8. Team formation is deterministic given (capability set, registry, resource budget).
9. No secret is ever persisted in source control.
10. Layer dependency direction (§2) is never violated.

Violating an invariant requires a written amendment to this document and is a **stop-and-report**
condition.
