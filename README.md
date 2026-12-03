# ORBIT-X

> A research-grade, open-source, self-organizing multi-agent intelligence operating
> system for autonomous spacecraft and spacecraft constellations.

**Project status: Milestone 1 / Phase 3 complete (Deterministic Backend, Digital Twin, Telemetry & Event Intelligence); Phase 4A (Agentic Intelligence Architecture) design complete.**

## Research question

> Can a dynamically self-organizing multi-agent architecture outperform fixed-agent
> architectures for autonomous spacecraft operations under constrained compute,
> communication, energy, and safety conditions?

## The central idea

```
MISSION GOAL
    ↓
META-AGENT
    ↓
INTELLIGENCE REQUIREMENT ANALYSIS
    ↓
DYNAMIC TEAM FORMATION
    ↓
SPECIALIZED AGENTS
    ↓
PLANNING / TOOL USE / ANALYSIS
    ↓
SIMULATION
    ↓
CRITIC / VERIFICATION
    ↓
SAFETY
    ↓
EXECUTION OR REPLAN
    ↓
OBSERVATION
    ↓
REFLECTION / MEMORY
    ↓
NEXT DECISION
```

ORBIT-X does **not** assume every mission requires the same fixed team of agents. The defining
feature is **self-organizing intelligence**: teams are formed per mission and reformed when
mission conditions change (e.g., a low-battery anomaly re-forms the team around Power + Fault
Diagnosis + Recovery + Safety).

## Absolute engineering principles (abridged)

1. Deterministic aerospace mathematics is **never** delegated to an LLM.
2. Orbital mechanics, spacecraft dynamics, attitude, power, safety limits, and command
   validation are deterministic software.
3. LLMs/agents own reasoning, planning, task decomposition, coordination, hypothesis
   generation, decision support, team formation, explanation, and recovery planning.
4. An LLM must never directly bypass the safety layer. No agent has unrestricted authority.
5. Every important action is structured, validated, permission-checked, safety-checked,
   simulated when appropriate, verified, and logged.
6. Simulation-before-execution is a core principle.
7. Every experiment is reproducible; every major autonomous decision is observable and traceable.
8. Open-source and locally runnable by default. No hard-coded secrets.
9. No fake telemetry or fake simulation results presented as real. Synthetic data is always
   explicitly labeled synthetic.
10. No feature exists merely because it sounds impressive — it must solve a defined problem
    or support a research hypothesis.

The complete, non-negotiable principles are in [`AGENTS.md`](AGENTS.md) and enforced
consistently across all documents.

## Documentation map (single source of truth)

| Document | Governs |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | Binding rules for every future coding agent |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System boundaries, subsystems, layers, invariants |
| [`docs/AGENT_CONTRACT.md`](docs/AGENT_CONTRACT.md) | Agent + Meta-Agent contracts, lifecycle, communication |
| [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) | Canonical typed schemas, units, frames, IDs |
| [`docs/EVENT_MODEL.md`](docs/EVENT_MODEL.md) | Event envelope, catalog, WebSocket streaming |
| [`docs/SAFETY.md`](docs/SAFETY.md) | Safety pipeline, risk levels, authorization, audit |
| [`docs/SIMULATION_INTERFACE.md`](docs/SIMULATION_INTERFACE.md) | Simulation abstraction, what-if semantics |
| [`docs/TECHNOLOGY_DECISIONS.md`](docs/TECHNOLOGY_DECISIONS.md) | Technology decision records, license strategy, hardware |
| [`docs/FRONTEND_DESIGN.md`](docs/FRONTEND_DESIGN.md) | Mission-control frontend vision and architecture |
| [`docs/TESTING_STRATEGY.md`](docs/TESTING_STRATEGY.md) | Test tiers, tooling, acceptance scenarios |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Security requirements |
| [`docs/RESEARCH.md`](docs/RESEARCH.md) | Baselines A–H, metrics, protocol, datasets, model strategy |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Milestones, engineering phases, definition of done |

## Reading order (new contributor)

1. `README.md`
2. `AGENTS.md`
3. `docs/ARCHITECTURE.md`
4. `docs/SAFETY.md`
5. The contract document that applies to your work area (agent / data / event / simulation)

## Target repository layout

Established in Phase 1 and later. **Phase 0 creates no empty directories.**

```
ORBIT_X/
├── backend/            # Python modular monolith (FastAPI, domain modules)
├── frontend/           # Next.js mission-control application
├── experiments/        # Research evaluation harness (baselines A–H)
├── scenarios/          # Versioned mission/fault scenario definitions (YAML/JSON)
├── tests/              # Test suites
├── config/             # Environment-aware configuration templates
├── docs/               # Engineering constitution (created in this phase)
└── AGENTS.md, README.md, .gitignore, .env.example
```

## Hardware baseline (constrains all design)

- CPU: 13th Gen Intel Core i7-13700HX
- RAM: 16 GB
- GPU: NVIDIA GeForce RTX 3050 Laptop GPU, 6 GB VRAM
- Storage: ~477 GB total, ~199 GB free
- OS: Windows 64-bit

Design consequence: local models are limited to small/quantized (≤ ~4B params at Q4) with
CPU fallback; PostgreSQL + simulation + agents must fit a modest memory budget. Cloud
infrastructure stays optional. See [`docs/TECHNOLOGY_DECISIONS.md`](docs/TECHNOLOGY_DECISIONS.md#hardware-constraints).

## Quickstart (Backend)

Requires Python 3.12+. From `backend/`:

```bash
pip install -e ".[dev]"
python -m ruff check app tests alembic
python -m pytest -q
python -m alembic upgrade head
python -m uvicorn app.api.main:app --reload --port 8000
```

Interactive API docs are served at `http://127.0.0.1:8000/docs`.

## License

License selection is intentionally **not finalized** in Phase 0 — choosing a license has
implications for a research project (dataset redistribution, derivative work, attribution)
and must be deliberate. See the [license strategy](docs/TECHNOLOGY_DECISIONS.md#license-strategy).
Until then, no license file exists and no rights are granted implicitly.
