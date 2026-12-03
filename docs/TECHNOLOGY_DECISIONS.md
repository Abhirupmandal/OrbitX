# ORBIT-X Technology Decisions

Status: **Phase 0 — Decision records. No dependencies are installed in this phase.**

Purpose: every major technology decision is recorded with rationale, alternatives, license,
hardware implications, and migration concerns. Nothing is chosen by default; unnecessary
technologies are explicitly marked as such.

Hardware baseline (constrains all choices):

- CPU: 13th Gen Intel Core i7-13700HX
- RAM: 16 GB
- GPU: NVIDIA GeForce RTX 3050 Laptop GPU — 6 GB VRAM
- Storage: ~477 GB total, ~199 GB free
- OS: Windows 64-bit

---

## 1. Decision summary table

| # | Decision | Verdict | Landing (milestone / phase) |
| --- | --- | --- | --- |
| D1 | Python 3.12+ (backend) | ADOPT | M1 / Phase 1 |
| D2 | FastAPI + Pydantic v2 + asyncio | ADOPT | M1 / Phase 1 |
| D3 | PostgreSQL | ADOPT | M1 / Phase 1 |
| D4 | Redis | DEFER (conditional) | only on measured need |
| D5 | Next.js + React + TypeScript | ADOPT | M1 / Phase 2 (frontend) |
| D6 | Tailwind CSS + shadcn/ui | ADOPT | M1 / Phase 2 |
| D7 | Three.js / R3F | PROBE | M1 / Phase 2 (Digital Twin) |
| D8 | ECharts vs Plotly | PROBE | M1–M2 (Telemetry) |
| D9 | Framer Motion | ADOPT (subtle) | M1 / Phase 2 |
| D10 | Basilisk | PROBE | M3–M4 (high-fidelity adapters) |
| D11 | Orekit | PROBE | M3–M4 (high-fidelity adapters) |
| D12 | poliastro/astropy/sgp4 (lightweight simulator) | PROBE | M1 / Phase 1 |
| D13 | PyTorch | DEFER | M4 / Phase 14 (fine-tune research) |
| D14 | Hugging Face | ADOPT (runtime, local) | M2 / Phase 4+ |
| D15 | pytest | ADOPT | M1 / Phase 1 |
| D16 | Docker | ADOPT (dev), optional | M1 / Phase 1 |
| D17 | OAuth2/self-hosted auth | ADOPT (later) | M2 / Phase 4+ |
| D18 | pgvector | DEFER until RAG phase | M2 / Phase 7 (RAG) |

---

## 2. Decision records

### D1 — Python 3.12+ (backend)
- **Purpose:** primary backend language.
- **Why:** domain fit (science/sim ecosystem), async support, ecosystem for AI/sim/ML.
- **Alternatives:** Go, Rust, Java. Rejected: slower ecosystem for AI/sim integration; Rust
  viable later only for hot deterministic kernels (probe if measured need).
- **Advantages:** ecosystem (Basilisk bindings, Orekit bridge, ML), fast iteration, team familiarity.
- **Disadvantages:** runtime performance; GIL for CPU-heavy work → worker processes for physics.
- **License:** PSF (permissive).
- **Hardware implications:** modest; physics CPU work offloaded to workers.
- **Migration concerns:** none.

### D2 — FastAPI + Pydantic v2 + asyncio
- **Purpose:** HTTP API, WebSocket streaming, typed schemas.
- **Why:** native async, typed request/response, OpenAPI from Pydantic models, first-class
  WebSocket support for the frontend event stream.
- **Alternatives:** Flask (sync, weaker WS), Django (+DRF, heavier), Litestar.
- **Advantages:** typed contracts from canonical schemas (single source of truth), speed,
  OpenAPI docs.
- **Disadvantages:** opinionated async patterns; needs discipline to keep domain logic out of routers.
- **License:** MIT.
- **Hardware implications:** minimal.
- **Migration concerns:** none.

### D3 — PostgreSQL
- **Purpose:** canonical store: missions, telemetry windows, events, plans, actions, safety
  records, experiments.
- **Why:** relational integrity for audit/experiments, JSONB for flexible payloads, future
  pgvector, battle-tested, open source.
- **Alternatives:** SQLite (single-user, fine for earliest dev; PG later), MongoDB (weaker
  relational guarantees).
- **Advantages:** integrity, extensions, maturity, licensing.
- **Disadvantages:** heavier than SQLite for tiny experiments; requires a server/container.
- **License:** PostgreSQL License (permissive).
- **Hardware implications:** fits 16 GB; tuning for telemetry volume later.
- **Migration concerns:** schema versioning handled via `schema_version`; migrations in Phase 1.

### D4 — Redis — **DEFERRED**
- **Purpose (candidate):** pub/sub fan-out, ephemeral caching, distributed locks.
- **Why deferred:** not needed for V0.1. PostgreSQL + asyncio suffices; adding Redis now is
  premature (principle 20).
- **When justified:** measured need for high-rate fan-out or cross-process coordination with
  demonstrated latency/throughput requirement.
- **License:** BSD-3.

### D5 — Next.js + React + TypeScript (frontend)
- **Purpose:** mission-control application.
- **Why:** component ecosystem (shadcn/ui, R3F), typed end-to-end (JSON Schema → TS), strong
  DX, SSR not required but available.
- **Alternatives:** Vite+React (lighter; still viable), Svelte, Vue.
- **Advantages:** ecosystem, type-safety, WebSocket/SSE support.
- **Disadvantages:** build complexity; node_modules weight.
- **License:** MIT.
- **Hardware implications:** dev machine fine.

### D6 — Tailwind CSS + shadcn/ui
- **Purpose:** design system foundation (dark aerospace UI).
- **Why:** utility-first speed, shadcn provides accessible primitives as source (no lock-in).
- **Alternatives:** MUI (heavier, opinionated), Radix raw, Chakra.
- **Advantages:** fully local, themable, no proprietary component licensing.
- **Disadvantages:** requires design discipline to avoid "generic dashboard" look.
- **License:** MIT.

### D7 — Three.js / React Three Fiber — **PROBE**
- **Purpose:** digital twin / constellation 3D visualization.
- **Why:** best-in-class 3D on the web; R3F integrates with React.
- **Alternatives:** CesiumJS (geospatial strength, heavier), regl/raw WebGL (too low-level).
- **Decision:** probe in a dedicated Phase-2 spike with a minimal scene; adopt only if it
  renders real state with acceptable complexity and performance on the 6 GB GPU target (dev
  machine renders in browser, not GPU-bound by server).
- **License:** MIT.

### D8 — ECharts vs Plotly — **PROBE**
- **Purpose:** dense telemetry/time-series and experiment charts.
- **Why:** both open source; ECharts (Apache-2.0) is strong on dense time-series and is
  tree-shakable; Plotly (MIT) has scientific conventions and interactions.
- **Decision:** evaluate both in a Phase-2 spike against telemetry density, WebSocket update
  rates, and bundle size; one will be adopted, not both.

### D9 — Framer Motion — **ADOPT (subtle)**
- **Purpose:** restrained, meaningful animation (state transitions, alert emphasis).
- **Why:** declarative, small when scoped. Animations must communicate real state changes
  only — no fake "AI activity" animations (frontend principle, [`FRONTEND_DESIGN.md`](FRONTEND_DESIGN.md)).
- **License:** MIT (motion); check license at adoption time.

### D10/D11 — Basilisk / Orekit — **PROBE, not installed now**
- **Purpose:** high-fidelity deterministic astrodynamics/simulation.
- **Why:** both are serious aerospace tools; avoiding "NASA/ESA copy" means using proven math
  engines behind our own interface (see [`SIMULATION_INTERFACE.md`](SIMULATION_INTERFACE.md)).
- **Basilisk:** C++/Python, ISC license, full sim framework, active community. Windows build
  effort and learning curve are real.
- **Orekit:** Java, Apache-2.0, high-precision propagation, JVM bridge (Py4J/pyoorekit) adds
  operational complexity.
- **Decision:** both are **probes**; a Phase-2 spike will benchmark each against V0.1
  scenarios (accuracy vs latency vs integration cost on this hardware). The interface makes
  either swappable. Lightweight Python physics (D12) carries the earliest slices.

### D12 — poliastro / astropy / sgp4 — **PROBE (early slice)**
- **Purpose:** lightweight propagation for the first vertical slice.
- **Why:** pure Python, permissive licenses (MIT/BSD), zero heavy build.
- **Limitation:** lower fidelity than Basilisk/Orekit; acceptable for early research, replaced
  behind the interface for final fidelity.

### D13 — PyTorch — **DEFERRED**
- **Purpose:** LoRA fine-tuning / quantized inference research (baselines F/G/H).
- **Why deferred:** not needed before Milestone 4 (Phase 14); install when fine-tuning research
  begins, on the 6 GB VRAM budget with 4-bit quantized small models (≤ ~4B params Q4) or CPU
  fallback.
- **License:** BSD-3. Hugging Face Transformers (Apache-2.0) runtime later.

### D14 — Hugging Face
- **Purpose:** local/quantized model runtime (transformers, sentence-transformers for RAG later).
- **Why:** open ecosystem, offline/local inference, quantization support.
- **Decision:** runtime library yes; **no reliance on HF Hub for core function** — models are
  cached locally once downloaded; metadata pinned.
- **License:** Apache-2.0 (library); model weights carry their own licenses — must be checked.

### D15 — pytest
- **Purpose:** test framework.
- **Why:** standard, fixtures, async support (`pytest-asyncio`), plugins.
- **Alternatives:** unittest (built-in, heavier boilerplate).
- **License:** MIT.

### D16 — Docker
- **Purpose:** dev environment (PostgreSQL), optional reproducibility.
- **Why:** reproducible environment for PG and later sim deps; Windows-native tooling preferred
  where feasible (WSL2 option).
- **Decision:** ADOPT for service containers in dev; **application itself stays local-first**
  and runnable without Docker (documented runbooks both ways).
- **Hardware implications:** container overhead modest; keep containers lean.

### D17 — OAuth2 / self-hosted auth
- **Purpose:** operator authentication/authorization.
- **Why deferred to Milestone 2+:** Phase 1 is research-local with no external exposure; auth
  lands with the frontend. Self-hosted provider (e.g., Keycloak) or lightweight JWT — decision
  at that phase.

### D18 — pgvector — **DEFERRED until RAG phase**
- Purpose: semantic memory / RAG embeddings.
- Why deferred: RAG is a Milestone 2 concern (Phase 7). pgvector keeps the stack to one
  database (vs a separate vector store).
- License: PostgreSQL extension (permissive).

---

## 3. Explicitly rejected (so they do not resurface)

| Technology | Rejection reason |
| --- | --- |
| Microservices first | Premature; modular monolith until extraction is evidenced |
| MongoDB | Relational integrity needed for audit/experiments |
| Cloud-only LLM APIs as required path | Principle 14: local-first, functional without paid APIs |
| Massive local models | 6 GB VRAM / 16 GB RAM — not practical |
| Custom orbital mechanics | Principle 1 + availability of proven engines |
| Generic CRUD dashboard approach | Frontend is a first-class visualization system |

---

## 4. License strategy

- Prefer permissive (MIT, BSD, Apache-2.0, ISC, PSF, PostgreSQL License) dependencies.
- Maintain a **dependency/license inventory** in Phase 1 (automated via
  `pip-licenses`/`license-checker` in CI; SBOM export).
- Flag any copyleft (GPL/AGPL) dependency explicitly before adoption; none are currently
  planned.
- Project license: **not finalized in Phase 0.** Research projects with datasets, derived
  simulators, and model artifacts have non-trivial licensing implications (redistribution of
  baselines, dataset licenses, attribution). A deliberate selection will be made at the start
  of Phase 1 with maintainer input; candidates are evaluated but no choice is locked.
- No dataset with redistribution restrictions enters the repo without verification
  ([`RESEARCH.md`](RESEARCH.md#dataset-strategy)).

---

## 5. Hardware constraints (design guardrails)

- Local model ceiling: **≤ ~4B params at Q4** on 6 GB VRAM, or CPU inference with quantized
  small models. Baselines D–H are the *research* (Milestone 4+), not a Phase-1 requirement.
- PostgreSQL + app + small model must coexist in 16 GB RAM; memory guards in the Model Router
  and Agent Runtime.
- Frontend dev on the laptop GPU/browser — 3D probes must stay modest.
- Cloud optional: all core paths run on this machine.

---

## 6. Migration concerns (global)

- **Schema versioning** from day one (`schema_version` on all canonical objects) so later
  migrations are explicit.
- **Interface-first sim** so swapping poliastro→Basilisk/Orekit is adapter work, not rework.
- **Modular monolith** boundaries marked in code (subsystem modules) so extraction later is
  mechanical.
- **Model router** isolates provider changes (local ↔ remote) without touching agents.
