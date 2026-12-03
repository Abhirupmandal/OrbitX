# ORBIT-X Roadmap

Status: **Milestone 0 — Phase 0.1 — Architecture Corrections. Documentation only.**

Work proceeds through **two levels of planning unit**, which must never be confused:

- **ENGINEERING PHASE** = a granular implementation unit with a single, testable definition of
  done. Phases are numbered sequentially across the whole project (`Phase 0` … `Phase 20`).
- **MILESTONE** = a collection of related engineering phases that together deliver a coherent
  capability (e.g., a running foundation, an intelligence layer, an evaluation). Milestones are
  numbered `0` … `7`.

Rules:

- A phase belongs to exactly one milestone.
- A milestone is complete only when **all** its phases meet their definitions of done.
- A milestone gates the next: **Milestone N+1 does not start until Milestone N is complete**
  (see [`AGENTS.md`](../AGENTS.md) — do not start Phase N+1 before Phase N's DoD is met).
- Phase numbering is global and sequential; it is not reset per milestone.

> Terminology note: earlier revisions of this document used "Phase 0–5" for coarse stages.
> Those coarse stages are now **milestones**; the word *phase* is reserved for the granular
> engineering units below. Exact numbering is preserved where stable (Phase 1 is still Backend
> Foundation) and may be adjusted only with a recorded decision.

---

## Milestone overview

| Milestone | Title | Phases | Status |
| --- | --- | --- | --- |
| **M0** | Architecture | Phase 0, Phase 0.1 | ✅ complete / ✅ current |
| **M1** | Foundation | Phase 1–3 | ⏳ |
| **M2** | Agentic Intelligence | Phase 4–7 | ⏳ |
| **M3** | Autonomous Operations | Phase 8–11 | ⏳ |
| **M4** | Adaptive Intelligence | Phase 12–14 | ⏳ |
| **M5** | Distributed Intelligence | Phase 15 | ⏳ |
| **M6** | Research | Phase 16–18 | ⏳ |
| **M7** | Product / Release | Phase 19–20 | ⏳ |

---

## MILESTONE 0 — Architecture

**Goal:** freeze the engineering constitution and its corrections so implementation never
re-litigates the boundaries.

### Phase 0 — Engineering Constitution ✅ (complete)
Deliverables: `README.md`, `AGENTS.md`, and `docs/*` (architecture, contracts, safety,
security, simulation, technology decisions, frontend, testing, research, roadmap).

Definition of done: vision, research question, boundaries, architecture, agent/Meta-Agent/tool
contracts, safety, simulation abstraction, events, data model, memory, model abstraction,
security, testing, experiments/reproducibility, frontend, technology decisions, dataset
strategy, repository structure, roadmap, hardware constraints, and license strategy all
documented with no major unresolved contradictions.

### Phase 0.1 — Architecture Corrections ✅ (current)
Deliverables (documentation only):

- Eight-layer architecture stated consistently (L0–L7; no layers merged).
- Simulator vs high-fidelity engine distinction made explicit
  ([`ARCHITECTURE.md`](ARCHITECTURE.md#9-simulation-strategy--lightweight-simulator-vs-high-fidelity-engines)).
- Milestone/Engineering-Phase terminology introduced (this document).
- Frontend state integrity rule added ([`AGENTS.md`](../AGENTS.md) §8,
  [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md) §7).
- Existing good architecture preserved unchanged (see §Preserved invariants).

Definition of done: all corrections applied, no good-architecture element weakened, no
remaining contradictions reported.

**Milestone exit:** constitution is stable; Phase 1 may begin.

---

## MILESTONE 1 — Foundation

**Goal:** a deterministic, observable, safe backend skeleton that proves the interfaces —
**without any LLM**.

### Phase 1 — Backend Foundation
- Modular monolith skeleton (`backend/`) with the eight-layer boundaries.
- Canonical schemas → JSON Schema artifacts + Pydantic models (single source of truth).
- Spacecraft domain model (orbit, attitude, power, thermal, comms, payload, fault).
- **Lightweight deterministic simulator** behind the Simulation Interface (development
  infrastructure; explicitly non-authoritative — see [`SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md)).
- Tool Runtime + Execution Gate (schema → permission → constraint → policy → simulation →
  verification → human → execute → audit) for the V0.1 tool set.
- Mission Orchestrator state machine driven by deterministic "dummy agents".
- Tests T1–T3 + T5 core; CI (lint, type-check, secret/dependency scans).
- Scenario library: nominal + low-battery definitions.

### Phase 2 — Digital Twin
- Rich spacecraft state model + subsystem coupling (power↔thermal↔attitude).
- State snapshot/restore, copy semantics for simulation, deterministic ground truth.
- Digital-twin focused tests; snapshot provenance enforcement.

### Phase 3 — Telemetry / Event Infrastructure
- Telemetry System: ingestion, validation, provenance, historical windows.
- Event System: full envelope, catalog subset, append-only PostgreSQL store, dedup/ordering.
- WebSocket hub scaffold for future frontend consumption.
- Observability/tracing foundations (run → task → tool spans).

**Milestone 1 exit:** deterministic vertical slice runs nominal + low-battery scenarios
end-to-end through the gate, emitting typed events; no LLM involved.

---

## MILESTONE 2 — Agentic Intelligence

**Goal:** introduce reasoning and self-organization, still bounded by the gate.

### Phase 4 — Agent Runtime
- AgentCard registry, lifecycle (activate/deactivate/drain), sync/async/parallel execution,
  handoff, cancellation, timeout, retry, structured results.

### Phase 5 — Meta-Agent / Dynamic Team Formation
- Meta-Agent requirement analysis; Capability Registry; deterministic Team Formation Engine;
  reformation on condition change; deactivation criteria; replan triggers.

### Phase 6 — Planning / Tool Calling
- Task Planner (task graph with dependencies and success criteria).
- Tool Runtime agent-facing path; structured tool calling; argument validation.

### Phase 7 — Memory / RAG
- Short-term + episodic memory; semantic memory + pgvector RAG over a curated, license-checked
  corpus with provenance; procedural memory (versioned strategies).

**Milestone 2 exit:** adaptive team formation runs the V0.1 mission with real local models;
memory/RAG integrated; frontend can render team formation from real events.

---

## MILESTONE 3 — Autonomous Operations

**Goal:** the safety-critical autonomy loop: simulate, verify, execute, recover.

### Phase 8 — Simulation Before Execution
- Mandatory pre-execution simulation for STATE_CHANGING/HIGH_RISK actions; worst-case bounds;
  Verification Layer (deterministic + Critic agent).

### Phase 9 — Fault Injection / Diagnosis
- Fault Lab: injection framework, anomaly detection, structured diagnosis with evidence.

### Phase 10 — Safety / Verification
- Policy engine, risk classes, human-approval queue, deterministic safe mode, audit
  hash-chaining; gate property tests.

### Phase 11 — Autonomous Recovery
- Recovery planning, simulated recovery evaluation, verified execution, recovery metrics.

**Milestone 3 exit:** low-battery (and additional) faults drive detect → diagnose → plan →
simulate → verify → recover, safely and observably.

---

## MILESTONE 4 — Adaptive Intelligence

**Goal:** make intelligence fit the hardware and improve through adversarial scrutiny.

### Phase 12 — Model Routing
- Model/Provider/Router abstractions; routing on complexity, latency, criticality, VRAM/RAM,
- capability, energy budget; local-first with CPU fallback.

### Phase 13 — Debate / Adversarial Intelligence
- Multi-agent debate, critic loops, structured disagreement resolution, confidence calibration.

### Phase 14 — Efficient AI / LoRA / Quantization
- Baselines F/G: LoRA fine-tuning and quantization studies within the 6 GB VRAM budget.

**Milestone 4 exit:** routing, debate, and efficiency baselines are measurable.

---

## MILESTONE 5 — Distributed Intelligence

**Goal:** scale from one spacecraft to a constellation.

### Phase 15 — Constellation Intelligence
- Constellation Coordinator, satellite agents, resource optimizer, inter-satellite comms,
  collision avoidance; Constellation View screen.

**Milestone 5 exit:** multi-spacecraft scenarios run under the same safety architecture.

---

## MILESTONE 6 — Research

**Goal:** produce defensible, reproducible evidence.

### Phase 16 — Benchmarking
- Full baseline matrix A–H under fixed seeds; metric catalog collection; experiment harness.

### Phase 17 — Red Team
- Adversarial/prompt-injection, unsafe-action, and security red-teaming; failure-injection
  hardening.

### Phase 18 — Research Analysis
- Significance analysis, confidence calibration analysis, findings report, reproducibility
  artifact bundle.

**Milestone 6 exit:** a complete, reproducible A–H evaluation with an analysis report.

---

## MILESTONE 7 — Product / Release

**Goal:** harden and release as open source.

### Phase 19 — Production Hardening
- Performance, reliability, security hardening; SBOM; license inventory finalized.

### Phase 20 — Open Source Release
- Project license finalized and applied; documentation; onboarding; release artifacts.

**Milestone 7 exit:** ORBIT-X released under a deliberate open-source license.

---

## Preserved invariants (must survive every phase)

The following Phase-0 decisions are **not** revisited by milestones or phases; changing any
requires a written amendment:

- proposal/execution separation
- Execution Gate (no bypass paths)
- capability-based team formation
- fail-closed behavior
- typed agent contracts
- typed events
- simulation/execution separation
- deterministic safe mode
- audit logging
- reproducibility requirements
- modular monolith architecture
- local-first model strategy
- frontend state integrity rule

## Roadmap principles

- **Interface-first:** Phase-0 boundaries (safety, simulation, events, contracts) are frozen.
- **Vertical slices:** each phase ships end-to-end capability, not a horizontal tech layer.
- **No premature scale:** constellation, LoRA, RAG, service extraction appear only when the
  research requires them.
- **Definition of done gates every phase, and each milestone gates the next.**
