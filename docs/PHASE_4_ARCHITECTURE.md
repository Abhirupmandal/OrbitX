# ORBIT-X Phase 4 — Agentic Intelligence Architecture

Status: **Phase 4A — Architecture & Research Design. DESIGN ONLY. No implementation.**

This document defines the architecture for introducing ORBIT-X's first AI/LLM-powered
intelligence layer. It adds a **reasoning** component on top of the frozen deterministic
system (Phases 0–3) without granting it any execution authority.

> **Precedence.** [`SAFETY.md`](SAFETY.md) remains the highest-authority design document.
> Nothing in this document may contradict it. Where this design appears to conflict with a
> Phase 0–3 contract, that is a defect in this document and must be reported, not resolved
> silently (see [`AGENTS.md`](../AGENTS.md) §5 and §7).

> **Frozen baseline.** Phase 4A does not modify, re-interpret, or extend the behavior of
> Phase 1 (deterministic foundation), Phase 2 (Digital Twin & Spacecraft State Engine), or
> Phase 3 (Telemetry Intelligence & Event Intelligence). Those subsystems remain
> authoritative for what they own.

---

## 1. Purpose and scope

### 1.1 Purpose

Design the first agentic layer of ORBIT-X: a **Mission Reasoning Agent** that consumes the
structured, machine-readable output of the deterministic system and produces **explainable,
constraint-aware decision *proposals*** — never execution commands.

### 1.2 The architectural objective (§2 of the Phase 4A prompt)

```
Deterministic Spacecraft Intelligence
                ↓
          AI Reasoning Layer
                ↓
      Structured Decision Proposal
                ↓
            Verification
                ↓
            Safety Gate
                ↓
      Human Approval / Execute
```

### 1.3 Hard constraints inherited from Phase 0–3

| Constraint | Source | Status in Phase 4A |
| --- | --- | --- |
| The LLM is never the source of truth for spacecraft state | [`AGENTS.md`](../AGENTS.md) §2.1–2.4 | Preserved |
| The LLM never directly mutates authoritative state | [`SAFETY.md`](SAFETY.md) §1.1 | Preserved |
| The LLM never directly executes commands | [`SAFETY.md`](SAFETY.md) §3 | Preserved |
| Deterministic math is software, not LLM | [`AGENTS.md`](../AGENTS.md) §2.2 | Preserved |
| Every state change crosses the Execution Gate | [`SAFETY.md`](SAFETY.md) §1.2 | Preserved (unchanged) |
| Simulation-before-execution for state-changing actions | [`SAFETY.md`](SAFETY.md) §4.7 | Preserved |
| Fail closed | [`SAFETY.md`](SAFETY.md) §1.5 | Extended to AI unavailability |

### 1.4 In scope (design only)

- Conceptual interfaces and typed contracts for an AI reasoning layer.
- Provenance and trust boundaries for AI inputs.
- A strict tool-permission model, in which execution is **not** an AI-callable capability.
- A bounded reasoning loop with deterministic fallback.
- A structured `DecisionProposal` output contract.
- A local-first, hardware-aware model abstraction (interface only).
- A memory-tier boundary (interface only; no RAG/embeddings).
- Failure modes, observability, and an evaluation/experiment design.

### 1.5 Out of scope (explicitly NOT in Phase 4A)

Production code, LLM dependencies, model downloads, external AI APIs, agent runtime
implementation, Meta-Agent, RAG, embeddings, vector databases, autonomous recovery or
replanning, dynamic agent formation, LoRA/QLoRA, model routing, execution authority,
database schema changes, and migrations. See §10 and
[`PHASE_4_DECISION_RECORDS.md`](PHASE_4_DECISION_RECORDS.md) §7.

---

## 2. Position within the frozen system

Phase 4A inserts a **new, read-only consumer** layer. It sits *beside* the Phase 3
intelligence output and *upstream* of the existing validation/safety pipeline. It does not
replace, wrap, or intercept any existing component.

```mermaid
flowchart TD
    subgraph Frozen["Phases 0–3 — FROZEN (authoritative)"]
        TEL["Telemetry (Phase 1/2)"]
        TWIN["Digital Twin<br/>authoritative spacecraft state"]
        INTEL["Telemetry Intelligence<br/>anomalies · correlations · incidents · priorities"]
        TOOLS["Tool Runtime<br/>8 deterministic tools"]
        SAFETY["Safety Policies + Verification"]
        GATE["Execution Gate<br/>fail-closed, the only path to effect"]
    end

    subgraph P4["Phase 4A — DESIGN ONLY (proposal-only)"]
        CTX["AI Context Assembler<br/>(read-only projection + provenance)"]
        AGENT["Mission Reasoning Agent<br/>LLM reasoning engine"]
        PROP["DecisionProposal<br/>(inert, structured)"]
    end

    TEL --> TWIN
    TWIN --> INTEL
    TWIN --> CTX
    INTEL --> CTX
    CTX --> AGENT
    AGENT -->|"read-only / simulation tool calls"| TOOLS
    TOOLS -->|"structured observations"| AGENT
    AGENT --> PROP
    PROP -->|"validation + safety (existing pipeline)"| SAFETY
    SAFETY --> GATE
    GATE -->|"human-approved execution only"| TWIN

    classDef frozen fill:#e8f0fe,stroke:#1a73e8;
    classDef p4 fill:#fef7e0,stroke:#f9ab00,stroke-dasharray: 5 3;
    class TEL,TWIN,INTEL,TOOLS,SAFETY,GATE frozen;
    class CTX,AGENT,PROP p4;
```

**Diagram 1 — Phase 4 system architecture.** Blue = frozen and authoritative. Amber dashed
= Phase 4A design (proposal-only). The only arrow into the Digital Twin from Phase 4 is
dashed-free and passes through Safety + Execution Gate + human approval.

### 2.1 Authority hierarchy (restated, non-negotiable)

```mermaid
flowchart TD
    A1["1 · Physical / deterministic constraints"] --> A2["2 · Safety rules"]
    A2 --> A3["3 · Deterministic validation"]
    A3 --> A4["4 · Execution Gate"]
    A4 --> A5["5 · Human authorization"]
    A5 --> A6["6 · AI proposal"]

    AI["AI proposal"] -.->|"may only ENTER at level 6"| A6
    AI -.->|"never outranks levels 1–5"| A1

    classDef hi fill:#fce8e6,stroke:#c5221f;
    classDef lo fill:#fef7e0,stroke:#f9ab00,stroke-dasharray: 5 3;
    class A1,A2,A3,A4,A5 hi;
    class A6,AI lo;
```

AI is the **lowest** authority in the system. It can propose; it can never approve, verify,
simulate its own way past checks, or execute. See [`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md).

---

## 3. Component map

| Component | Phase | Responsibility | Authority |
| --- | --- | --- | --- |
| Digital Twin | 2 (frozen) | Authoritative spacecraft state | **Authoritative** |
| Telemetry Intelligence | 3 (frozen) | Anomalies, correlations, incidents, priorities | **Authoritative (analysis)** |
| Tool Runtime | 1 (frozen) | Deterministic READ / STATE_CHANGING tools | Deterministic |
| Execution Gate | 1 (frozen) | The only path from intent to effect | **Authoritative (gating)** |
| **Context Assembler** | 4B (design) | Read-only projection → typed `AiContext` + provenance | Consumer |
| **Agent Runtime** | 4B (design) | Bounded loop, budgets, fallbacks | Consumer |
| **Model Adapter** | 4B (design) | Local-first inference abstraction | Untrusted compute |
| **Mission Reasoning Agent** | 4C (design) | Reason → propose | Proposal-only |
| **Tool Broker (AI-facing)** | 4D (design) | Exposes a *permission-filtered* view of the Tool Runtime | Enforcing |
| **Verifier / Critic** | 4E (design) | Independent check of proposals | Advisory-to-gate |
| **AI Trace Store** | 4F (design) | Structured AI observability records | Append-only |

Shared-state rule: **no Phase 4 component mutates Phase 0–3 state**. Every AI-facing read is
a projection (a deep copy or a serialized snapshot). Every written artifact is either (a) an
append-only AI trace record or (b) an inert `DecisionProposal`. Neither is a spacecraft state.

---

## 4. AI context flow

The agent never receives "raw state." It receives an assembled, provenance-tagged projection
whose schema is defined in §5. The flow is:

```mermaid
sequenceDiagram
    participant O as Operator / Scheduler
    participant CA as Context Assembler
    participant TW as Digital Twin (frozen)
    participant IN as Intelligence (frozen)
    participant RT as Agent Runtime
    participant AG as Mission Reasoning Agent
    participant TB as AI Tool Broker (read/sim only)

    O->>CA: request analysis (mission_id, trigger)
    CA->>TW: read snapshot (versioned, provenance)
    CA->>IN: read anomalies / incidents / priorities
    CA->>CA: assemble typed AiContext + provenance envelope
    CA->>RT: AiContext
    RT->>AG: reason over context
    loop bounded (max iterations / tool calls / tokens)
        AG->>TB: tool request (read-only / simulation)
        TB->>TB: permission-filter + schema validate
        TB-->>AG: structured observation (provenance-tagged)
    end
    AG->>RT: DecisionProposal (structured, schema-validated)
    RT-->>O: proposal (+ trace)
```

**Diagram 2 — AI context flow.** Every arrow into the agent is a *read*. The agent has no
arrow to the Execution Gate.

### 4.1 Determinism boundary

| Layer | Deterministic? | Note |
| --- | --- | --- |
| Context assembly | **Yes** | Same inputs + same state version ⇒ byte-identical context (modulo documented sampling seed). |
| Tool execution | **Yes** | Existing tools are deterministic. |
| LLM reasoning | **No** | Probabilistic by nature; captured via seed + model/version pinning for reproducibility *to the extent supported by the model*. |
| Validation / safety / gate | **Yes** | Frozen and unchanged. |

The non-determinism of the model is **quarantined** inside the reasoning layer. Everything
upstream and downstream of it stays deterministic and reproducible.

---

## 5. Trust boundaries

```mermaid
flowchart LR
    subgraph T1["Trusted: deterministic core"]
        DT["Digital Twin"]
        IE["Intelligence Engine"]
        TR["Tool Runtime"]
        GATE["Execution Gate"]
    end
    subgraph T2["Semi-trusted: assembler"]
        CA["Context Assembler"]
    end
    subgraph T3["Untrusted compute"]
        MD["Model Adapter / LLM"]
    end
    subgraph T4["Quarantined: future memory inputs"]
        RAG["RAG corpus / external text<br/>(NOT in Phase 4A)"]
    end

    DT --> CA
    IE --> CA
    CA --> MD
    TR -.->|"observations only"| MD
    RAG -.->|"data, never instructions"| MD
    MD -->|"proposal (inert)"| GATE

    classDef t1 fill:#e6f4ea,stroke:#137333;
    classDef t2 fill:#e8f0fe,stroke:#1a73e8;
    classDef t3 fill:#fce8e6,stroke:#c5221f;
    classDef t4 fill:#f1f3f4,stroke:#5f6368,stroke-dasharray: 5 3;
    class DT,IE,TR,GATE t1;
    class CA t2;
    class MD t3;
    class RAG t4;
```

**Trust rules**

1. **Trusted core** produces facts. Facts may be used as evidence.
2. **Assembler** is trusted to *type* and *tag* facts with provenance, but is a pure function
   of the trusted core — it cannot invent facts.
3. **Model/LLM is untrusted compute.** Its output is a *hypothesis*, never a fact, until
   independently verified ([`SAFETY.md`](SAFETY.md) §4.10 and §6).
4. **External text** (future RAG) is *data, never instructions* — the Phase 0
   prompt-injection invariant, carried forward unchanged.

> **"LLM outputs are hypotheses/proposals until independently verified."**

---

## 6. Model abstraction (design only)

Local-first, hardware-aware, provider-agnostic. No model is hard-coded; no proprietary API is
required.

```mermaid
flowchart TD
    AR["AgentRuntime<br/>(agent logic, model-agnostic)"] --> MI["ModelInterface<br/>(abstract)"]
    MI --> MA["ModelAdapter<br/>(concrete: local runtime)"]
    MA --> MP["ModelProvider<br/>(local weights)"]
    MP --> CM["CPU fallback"]
    MP --> GM["GPU local inference"]
    MI -.->|"future, non-default"| RR["ModelRouter"]
    RR -.->|"future, optionally"| RM["Remote provider<br/>(documented, opt-in)"]

    classDef now fill:#e6f4ea,stroke:#137333;
    classDef future fill:#f1f3f4,stroke:#5f6368,stroke-dasharray: 5 3;
    class AR,MI,MA,MP,CM,GM now;
    class RR,RM future;
```

**Diagram 7a — Model abstraction.** Solid = Phase 4B target shape (design). Dashed = future;
must not be implemented in Phase 4A.

### 6.1 Conceptual interface

```
ModelInterface            # the ONLY surface AgentRuntime depends on
    infer(request: InferenceRequest) -> InferenceResponse
    capabilities() -> ModelCapabilities

InferenceRequest
    messages          list[Message]        # typed: system / user / tool
    tools             list[ToolSchema]     # permission-filtered, read/sim only
    response_schema   JSONSchema           # forces structured output
    max_tokens        int                  # bounded
    temperature       float
    seed              int | null           # reproducibility where supported
    timeout_s         float

InferenceResponse
    content           StructuredValue | null
    usage             Usage{tokens_in, tokens_out, calls, latency_ms}
    model_ref         ModelRef{provider, model, version, quantization}
    finish_reason     enum[STOP, LENGTH, TOOL_CALL, ERROR]
    raw_error         Error | null
```

### 6.2 Hardware-aware requirements (§15)

| Constraint | Design response |
| --- | --- |
| 6 GB VRAM ceiling | Support small quantized models (≤ ~4B at Q4) and CPU fallback. |
| Limited context window | Context assembler performs **deterministic summarization + truncation** with explicit "omitted" markers; never silently drops. |
| Bounded inference | Per-call `max_tokens`, `timeout_s`; per-run token/time budgets. |
| CPU fallback | Adapter must be able to run on CPU (slower, same interface). |
| GPU when available | Adapter uses GPU if present; no logic changes. |
| Model replacement | Agent logic depends only on `ModelInterface`; swapping weights changes nothing else. |

No assumption of a frontier model. No assumption of cloud/compute. No design around
unlimited resources.

---

## 7. Memory architecture (design only)

Four tiers, all **interface-only** in Phase 4A. No storage is implemented; no embeddings; no
vector database; no RAG.

```mermaid
flowchart LR
    subgraph ST["Short-term memory"]
        CTX["Current reasoning context<br/>(ephemeral, per run)"]
    end
    subgraph EP["Episodic memory (future)"]
        RUNS["Past missions, incidents,<br/>decisions, outcomes"]
    end
    subgraph SE["Semantic memory (future, RAG)"]
        KNOW["Spacecraft / domain knowledge"]
    end
    subgraph PR["Procedural memory (future)"]
        PROC["Validated operational procedures"]
    end

    ST --> AG["Mission Reasoning Agent"]
    EP --> AG
    SE --> AG
    PR --> AG
    AG -->|"append-only write (future)"| EP

    classDef now fill:#e6f4ea,stroke:#137333;
    classDef future fill:#f1f3f4,stroke:#5f6368,stroke-dasharray: 5 3;
    class CTX now;
    class RUNS,KNOW,PROC future;
```

**Diagram 7b — Memory boundary.**

| Tier | Phase 4A | Read scope (future) | Write scope (future) | Trust |
| --- | --- | --- | --- | --- |
| Short-term | Interface only | current run | current run | Trusted (assembled) |
| Episodic | Interface only | read | append-only via runtime | Semi-trusted (provenance) |
| Semantic | Interface only | read | curator-only | **Quarantined until verified** |
| Procedural | Interface only | read | human-validated only | Trusted only when validated |

**Rules.** (a) No tier may override the Digital Twin. (b) Semantic memory is *data, never
instructions*. (c) Memory writes are append-only and cannot write audit logs. (d) Retrieval is
out of scope until Phase 4B+.

---

## 8. Reasoning loop (conceptual)

```
MISSION
  ↓
CONTEXT ASSEMBLY            (deterministic, read-only)
  ↓
AGENT REASONING             (LLM)
  ↓
TOOL REQUEST → DETERMINISTIC TOOL → OBSERVATION   (bounded loop)
  ↓
CANDIDATE PLAN
  ↓
VALIDATION                  (deterministic)
  ↓
SAFETY CHECK                (deterministic)
  ↓
DECISION PROPOSAL           (inert)
  ↓
HUMAN / FUTURE AUTONOMOUS AUTHORITY
```

Loop guarantees (all enforced by the Agent Runtime, not by the model):

- bounded iterations (`max_iterations`),
- wall-clock `timeout_s`,
- `max_tool_calls`,
- token/resource budgets,
- failure handling (see [`PHASE_4_ARCHITECTURE.md`](PHASE_4_ARCHITECTURE.md) §9 and
  [`PHASE_4_EVALUATION_DESIGN.md`](PHASE_4_EVALUATION_DESIGN.md)),
- malformed-output handling,
- hallucination handling (evidence requirement),
- deterministic fallback.

---

## 9. Failure handling (design summary)

Full matrix in [`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md) §6 and
[`PHASE_4_ARCHITECTURE.md`](PHASE_4_ARCHITECTURE.md) §9. The governing pattern is:

```
Failure → Detection → Response → Safe fallback → Event/logging → Recovery path
```

**Safe fallback rule.** If the AI layer cannot produce a *valid, evidence-backed* proposal,
the system does **not** improvise. It either (a) returns "insufficient evidence / no
proposal", or (b) defers to the deterministic baseline. Execution never occurs as a
side-effect of an AI failure.

```mermaid
flowchart TD
    S["AI run starts"] --> Q{"valid structured<br/>proposal?"}
    Q -- no --> FB["Deterministic fallback<br/>or 'no proposal'"]
    Q -- yes --> E{"evidence sufficient?"}
    E -- no --> REF["Refuse: insufficient evidence"]
    E -- yes --> V["Validation + Safety (existing)"]
    V --> G["Execution Gate"]
    G -->|approved + human| X["Authorized execution"]
    G -->|rejected| H["Hold / reject (fail closed)"]
    FB --> LOG["AI trace event"]
    REF --> LOG
    H --> LOG

    classDef ai fill:#fef7e0,stroke:#f9ab00;
    classDef det fill:#e6f4ea,stroke:#137333;
    class S,Q,E ai;
    class FB,REF,V,G,H,X,LOG det;
```

**Diagram 8 — Failure / fallback flow.**

---

## 10. Future multi-agent extension (design point only)

The Mission Reasoning Agent is designed to become **one member** of a future multi-agent team.
Nothing about that team is implemented in Phase 4A.

```mermaid
flowchart TD
    MA["META-AGENT<br/>(Phase 5 — not implemented)"] --> TFE["TEAM FORMATION ENGINE<br/>(Phase 5 — not implemented)"]
    TFE --> TEAM["DYNAMIC AGENT TEAM"]
    TEAM --> M["Mission Agent"]
    TEAM --> O["Orbit Agent"]
    TEAM --> P["Power Agent"]
    TEAM --> TH["Thermal Agent"]
    TEAM --> C["Comms Agent"]
    TEAM --> F["Fault Diagnosis Agent"]
    TEAM --> R["Recovery Agent"]
    TEAM --> S["Safety Agent"]
    TEAM --> SM["Simulation Agent"]
    TEAM --> CR["Critic Agent"]
    TEAM --> VF["Verification Agent"]
    M -.->|"Phase 4C: first standalone member"| P4["Mission Reasoning Agent (Phase 4C)"]

    classDef future fill:#f1f3f4,stroke:#5f6368,stroke-dasharray: 5 3;
    classDef now fill:#e6f4ea,stroke:#137333;
    class MA,TFE,TEAM,O,P,TH,C,F,R,S,SM,CR,VF future;
    class M,P4 now;
```

**Diagram 6 — Future multi-agent extension.** Only the single Mission Reasoning Agent is in
scope for Phase 4.

**Compatibility requirement.** The Phase 4 `AgentContract` (see
[`PHASE_4_AGENT_CONTRACT.md`](PHASE_4_AGENT_CONTRACT.md)) must be a *superset-compatible*
refinement of the Phase 0 [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md): the same `AgentCard`,
`AgentTask`, `AgentResult`, capability IDs, and message kinds, with AI-specific fields added,
so that a future Team Formation Engine can roster the agent without redesign.

---

## 11. Phase boundary

| Phase | Deliverable | Status |
| --- | --- | --- |
| **4A** | Architecture / research design (this document set) | **← current (design only)** |
| 4B | Agent runtime + model adapter | Not started |
| 4C | Mission Reasoning Agent | Not started |
| 4D | Tool calling + simulation reasoning | Not started |
| 4E | Verification / critic | Not started |
| 4F | Evaluation + benchmarking | Not started |
| 5 | Meta-Agent + dynamic team formation | Not started |
| Future | Memory/RAG · adaptive routing · LoRA/QLoRA · quantization optimization · autonomous replanning · self-healing · constellation intelligence | Not started |

No future feature is pulled forward into 4A.

---

## 12. Repository placement (proposed, not created)

No directories are created in Phase 4A. The proposed future layout keeps AI code clearly
separated from the frozen deterministic packages:

```
backend/app/ai/                      # NEW in Phase 4B — never imported by Phase 1–3 code
    context/          # typed AiContext + assembler (read-only projections)
    runtime/          # AgentRuntime (loop control, budgets, fallbacks)
    model/            # ModelInterface + adapters (local-first)
    agents/           # MissionReasoningAgent (Phase 4C)
    tools/            # AI tool broker (permission-filtered READ/SIM views)
    contracts/        # DecisionProposal, AiContext, provenance types
```

**Import-direction rule (enforced by review, later by lint):**

```
app/ai/*  →  may import  →  app.domain/*, app.tools/*, app.intelligence/*, app.twin/*
app/domain/*, app.tools/*, app.intelligence/*, app.twin/*, app.safety/*  →  MUST NOT import  →  app/ai/*
```

This guarantees the frozen system never depends on the AI layer — it can be removed without
affecting Phase 1–3 behavior.

---

## 13. Design invariants (acceptance checklist)

- [ ] AI is authority level 6 (lowest); never outranks safety.
- [ ] No AI path to spacecraft state except through the Execution Gate + human approval.
- [ ] Execution is not an AI-callable tool.
- [ ] Every AI input is provenance-tagged; no ambiguous "magic state".
- [ ] `DecisionProposal` is inert and typed; FACT/INFERENCE/ASSUMPTION/PROPOSAL are separated.
- [ ] Reasoning loop is bounded (iterations, time, tools, tokens) with deterministic fallback.
- [ ] Model abstraction is local-first, provider-agnostic, hardware-aware.
- [ ] Memory tiers are interface-only; no RAG/embeddings.
- [ ] Import direction is one-way (Phase 4 → phases 1–3 only).
- [ ] No Phase 1–3 code, schema, migration, or behavior is modified.

---

## 14. Related documents

- [`PHASE_4_RESEARCH_DESIGN.md`](PHASE_4_RESEARCH_DESIGN.md) — research question, variables, baselines, metrics.
- [`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md) — authority hierarchy + failure matrix.
- [`PHASE_4_AGENT_CONTRACT.md`](PHASE_4_AGENT_CONTRACT.md) — Mission Reasoning Agent, permissions, reasoning loop.
- [`PHASE_4_TOOL_CONTRACT.md`](PHASE_4_TOOL_CONTRACT.md) — tool permissions and enforcement.
- [`PHASE_4_EVALUATION_DESIGN.md`](PHASE_4_EVALUATION_DESIGN.md) — scenarios A–J, metrics, ground truth.
- [`PHASE_4_DECISION_RECORDS.md`](PHASE_4_DECISION_RECORDS.md) — design decision records, risks, open questions.
- Frozen contracts: [`SAFETY.md`](SAFETY.md), [`SECURITY.md`](SECURITY.md), [`ARCHITECTURE.md`](ARCHITECTURE.md),
  [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md), [`EVENT_MODEL.md`](EVENT_MODEL.md), [`RESEARCH.md`](RESEARCH.md).
