# ORBIT-X Phase 4 — Agent Contract

Status: **Phase 4A — Agent contract design only. No implementation. No agent is created.**

This document defines the **Mission Reasoning Agent**: the first AI/LLM-powered actor in
ORBIT-X. It is a *superset-compatible* refinement of the Phase 0
[`AGENT_CONTRACT.md`](AGENT_CONTRACT.md), so that the agent can later become one member of a
Phase 5 team without redesign.

> The agent **proposes; it never executes.** Its output is an inert `DecisionProposal`.

---

## 1. Agent identity (`AgentCard`-compatible)

The Mission Reasoning Agent advertises the same `AgentCard` shape as Phase 1–3 agents, extended
with AI-specific fields (marked ★).

```
AgentCard
  agent_id            "agent.mission_reasoning"
  name                "Mission Reasoning Agent"
  role                "mission_analysis_and_decision_proposal"
  description         "Reasons over deterministic spacecraft intelligence; proposes only."
  capabilities        ["mission_analysis", "decision_proposal", "situation_explanation"]  ★ capability IDs
  allowed_tools       [ read-only + simulation tools … ]      # NEVER includes execution
  risk_ceiling        READ                                    # proposal-only; cannot exceed READ
  memory_read_scopes  ["short_term", "episodic(opt)", "semantic(opt)", "procedural(opt)"]
  memory_write_scopes []                                      # append-only via runtime, future
  model_configuration {kind: "llm", provider: <local>, model: <pinned>, version: <pinned>,
                       quantization: <level>, temperature: <t>, seed: <s>}                  ★
  permissions         {ai_levels: [READ_ONLY, SIMULATION_ONLY, PROPOSAL_ONLY]}             ★
  constraints         {max_iterations, max_tool_calls, max_tokens, timeout_s}              ★
  status              INACTIVE
  health              HEALTHY
```

### 1.1 Responsibilities

- Understand the mission objective.
- Summarise the current operational situation.
- Reason over structured spacecraft information.
- Identify relevant subsystems.
- Formulate candidate actions.
- Request deterministic tools when necessary (read-only / simulation).
- Explain reasoning in structured form.
- Identify uncertainty.
- Produce a machine-readable **decision proposal**.

### 1.2 Non-responsibilities (forbidden)

- Changing spacecraft state.
- Directly executing commands.
- Overriding safety rules.
- Modifying telemetry.
- Modifying Digital Twin truth.
- Modifying anomaly results.
- Modifying incidents.
- Bypassing verification.
- Bypassing the Execution Gate.
- Inventing physical state.
- Replacing deterministic orbital mechanics.
- Replacing deterministic safety checks.

---

## 2. LLM role

The LLM is a **REASONING ENGINE**. It is **not** a physics engine, a control system, a safety
controller, a database, a spacecraft simulator, a source of truth, or an execution authority.

> **LLM outputs are hypotheses/proposals until independently verified.**

---

## 3. Permission model (§10)

| Level | Meaning | Grant in Phase 4 |
| --- | --- | --- |
| `READ_ONLY` | Query state/telemetry/intelligence; deterministic tools with no effect | **Granted** |
| `SIMULATION_ONLY` | What-if prediction with no state effect | **Granted** |
| `PROPOSAL_ONLY` | Emit an inert `DecisionProposal` | **Granted** |
| `EXECUTION_RESTRICTED` | Apply a state change through the gate | **NOT granted** |

Representation in the future `AgentContract`:

```
AgentPermissions
  ai_levels            [READ_ONLY, SIMULATION_ONLY, PROPOSAL_ONLY]
  allowed_tools        subset of the AI tool surface (see TOOL_CONTRACT)
  risk_ceiling         READ
  memory_read_scopes   [...]
  memory_write_scopes  []          # future: append-only episodic
  can_execute          false       # hard-coded false in Phase 4; not a model-set field
```

`can_execute` is **not** derivable from anything the model outputs and cannot be raised by the
agent. It is set by configuration in the trusted plane only.

---

## 4. Structured input contract (§7)

The canonical object handed to the agent. It is a **projection** of trusted sources, never a
live handle. Schema is conceptual; every field carries provenance (§5).

```
AiContext
  context_id            ULID
  generated_at          ISO-8601 UTC
  trace_id              ULID
  state_version         int                 # Digital Twin version this projection was built from
  trigger               enum[SCHEDULED, ANOMALY, OPERATOR, REPLAN_REQUEST]

  MissionContext
    mission_id          ULID
    mission_type        enum
    objective           str
    priority            enum[LOW, NORMAL, HIGH, CRITICAL]
    deadline            ISO-8601 UTC | null
    constraints         list[Constraint]

  SpacecraftContext
    spacecraft_id       str
    operational_mode    enum
    orbit_state         {…}
    attitude_state      {…}                 # quaternions (canonical)
    power_state         {…}
    thermal_state       {…}
    communication_state {…}
    payload_state       {…}
    health_state        {…}

  TelemetryContext
    recent_signals      list[SignalSummary]
    data_quality        DataQualitySummary
    trends              list[Trend]
    anomalies           list[AnomalySignal]  # from Phase 3

  IncidentContext
    active_incidents    list[Incident]       # from Phase 3
    severity            Severity
    priority            AlertPriority
    correlations        list[Correlation]

  ResourceContext
    battery             {soc, energy_wh}
    communication_budget units_remaining
    computational_budget tokens/time remaining
    mission_time        {elapsed_s, remaining_s | null}
    available_actuators list[ToolRef]
    available_tools     list[ToolRef]        # read/sim only

  SafetyContext
    forbidden_actions   list[str]
    hard_constraints    list[Constraint]     # read-only mirror of policy
    approval_requirements list[str]

  HistoricalContext
    relevant_previous_incidents list[IncidentRef]
    previous_decisions  list[DecisionRef]
    previous_outcomes   list[OutcomeRef]

  Provenance            ProvenanceEnvelope        # §5, mandatory
  Omissions             list[Omission]            # what was truncated, and why
```

**Rules.**

- The context is a *projection*: mutating it cannot affect the Digital Twin.
- The `SafetyContext` is an **informational mirror**; it does not grant or waive anything. The
  authoritative policy check happens in the gate.
- `Omissions` makes truncation explicit; the agent is told what it does **not** have.

---

## 5. Provenance (§8)

Every input is traceable to a deterministic ORBIT-X source. There is no ambiguous "magic state".

```
Provenance
  source_subsystem     enum[TELEMETRY, TWIN, INTELLIGENCE, SIMULATION, POLICY, MISSION]
  source_record_id     ULID | null        # event/record/snapshot id
  observation_timestamp ISO-8601 UTC
  state_version        int | null         # Digital Twin version, where applicable
  confidence           float [0,1] | null
  quality              enum[VALID, SUSPECT, INVALID, OUT_OF_RANGE, STALE] | null
  data_freshness_s     float
  epistemic            enum[OBSERVED, DERIVED, PREDICTED]
  source_kind          enum[SIMULATED, REAL]      # never inferred from content
  correlation_ref      ULID | null
  incident_ref         ULID | null
```

`ProvenanceEnvelope` = `{refs: list[Provenance]}` — every material element of `AiContext`
carries (or references) a `Provenance`. Material claims in the output (§6) must cite them.

---

## 6. Structured output contract (§12)

```
DecisionProposal
  proposal_id                 ULID
  mission_id                  ULID
  agent_id                    str
  objective                   str
  situation_summary           str                 # concise; INFERENCE-labelled
  assumptions                 list[Assumption]    # each ASSUMPTION-labelled
  proposed_actions            list[ProposedActionRef]   # references, not execution commands
  expected_outcomes           list[ExpectedOutcome]
  risks                       list[Risk]
  constraints_checked         list[ConstraintCheck]
  tools_used                  list[ToolCallRef]
  evidence                    list[EvidenceRef]   # ORB provenance refs
  confidence                  float [0,1]
  uncertainty                 list[UncertaintyItem]
  requires_human_approval     bool
  validation_status           enum[UNTESTED, VALID, INVALID, INSUFFICIENT_EVIDENCE]
  safety_status               enum[UNCHECKED, PASSED, REJECTED]   # filled by the gate, not the model
  timestamp                   ISO-8601 UTC
```

### 6.1 Epistemic separation (mandatory)

Every statement in the proposal is typed into exactly one category. The architecture must never
blur these:

| Category | Meaning | Example label |
| --- | --- | --- |
| **FACT** | Directly read from a trusted source; carries a `Provenance` | `battery_soc=0.22 @ twin#v41` |
| **INFERENCE** | Derived from facts by reasoning; must cite its premises | "power deficit is widening" |
| **ASSUMPTION** | Taken as true without evidence; must be flagged and testable | "eclipse lasts ≥ 30 min" |
| **PROPOSAL** | A recommended action; inert until verified + approved | "reduce payload load" |

A proposal with an **unlabelled** claim is invalid (schema-level rejection).

`ProposedActionRef` points at a `ProposedAction` (the existing Phase 0–3 contract, see
[`SAFETY.md`](SAFETY.md) §2). The proposal *references* it; it does not execute it.

```mermaid
flowchart TD
    CTX["AiContext (read-only projection)"] --> AG["Mission Reasoning Agent"]
    AG --> FACT["FACT<br/>(from provenance)"]
    AG --> INF["INFERENCE<br/>(cites premises)"]
    AG --> ASM["ASSUMPTION<br/>(flagged, testable)"]
    AG --> PROP["PROPOSAL<br/>(inert recommendation)"]
    FACT --> DP["DecisionProposal"]
    INF --> DP
    ASM --> DP
    PROP --> DP
    DP --> VAL["Validation + Safety (frozen)"]
    VAL --> GATE["Execution Gate"]
    GATE -->|"approved + human"| EXE["Authorized execution"]
    GATE -->|"rejected / held"| STOP["No effect (fail closed)"]

    classDef ai fill:#fef7e0,stroke:#f9ab00;
    classDef det fill:#e6f4ea,stroke:#137333;
    class CTX,AG,FACT,INF,ASM,PROP,DP ai;
    class VAL,GATE,EXE,STOP det;
```

**Diagram 4 — Decision proposal flow.** Note the two epistemic gates: claims must be labelled
before they enter the proposal, and the proposal must pass the frozen pipeline before any effect.

---

## 7. Reasoning loop (§11)

Conceptual loop, with all bounds enforced by the **runtime** (never by the model):

```mermaid
flowchart TD
    M["MISSION"] --> CA["CONTEXT ASSEMBLY (deterministic)"]
    CA --> AR["AGENT REASONING (LLM)"]
    AR --> BUD{"budget ok?<br/>iterations · tools · tokens · time"}
    BUD -- no --> FB["deterministic fallback / no proposal"]
    BUD -- yes --> TOOL{"tool request?"}
    TOOL -- yes --> DT["DETERMINISTIC TOOL (read/sim)"]
    DT --> OBS["OBSERVATION (provenance-tagged)"]
    OBS --> AR
    TOOL -- no --> CP["CANDIDATE PLAN"]
    CP --> VALN["VALIDATION (deterministic)"]
    VALN --> SAFE["SAFETY CHECK (deterministic)"]
    SAFE --> DP["DECISION PROPOSAL (inert)"]
    DP --> AUTH["HUMAN / FUTURE AUTONOMOUS AUTHORITY"]

    classDef ai fill:#fef7e0,stroke:#f9ab00;
    classDef det fill:#e6f4ea,stroke:#137333;
    class M,CA,AR,BUD,TOOL,OBS,CP,DP ai;
    class DT,FB,VALN,SAFE,AUTH det;
```

Required guarantees:

| Guarantee | Mechanism |
| --- | --- |
| Bounded iterations | `max_iterations` counter in runtime |
| Timeout | Wall-clock `timeout_s` per run and per call |
| Tool-call limit | `max_tool_calls` |
| Token/resource limit | `max_tokens` + resource sampling |
| Failure handling | §8 + [`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md) §6 |
| Malformed-output handling | Schema re-validation; one re-prompt; then fallback |
| Hallucination handling | Evidence requirement (§9) |
| Deterministic fallback | Baseline A behaviour, always available |

---

## 8. Failure handling (agent view)

The agent runtime owns F1–F16 from
[`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md) §6. The agent never sees a failure
as an excuse to invent state: on any unrecoverable failure it returns
`validation_status = INSUFFICIENT_EVIDENCE` (or the run is aborted and the deterministic
baseline stands).

---

## 9. Hallucination defense (§13)

| Mechanism | Design |
| --- | --- |
| Structured outputs | Model must fill the `DecisionProposal` schema; free prose is not a data channel. |
| Schema validation | Pydantic-style validation; failure ⇒ reject/re-prompt/fallback. |
| Evidence requirements | Every material claim must cite a `Provenance` ref or an observation. |
| Provenance checks | Refs are verified against the assembled context; dangling refs are rejected. |
| Tool verification | Tool outputs are the tool's real structured result, not model paraphrase. |
| Deterministic cross-checking | Numeric claims are compared to the projected values. |
| Unsupported-claim detection | Uncited material claims ⇒ strip or reject. |
| Confidence/uncertainty | Explicit `confidence` + `uncertainty` fields; calibrated later (§4.5 of research design). |
| Refusal | When required data is missing, the agent **must** refuse. |

**Preference rule:** the system prefers *"I do not have sufficient evidence"* over inventing
spacecraft information. Refusal is a **success mode**, not a failure (Scenario F).

---

## 10. Memory access (§16)

| Tier | Phase 4 access | Trust | Notes |
| --- | --- | --- | --- |
| Short-term | Read (assembled context) | Trusted | Per-run, ephemeral |
| Episodic | Read (opt.) / append-write (future) | Semi-trusted | Via runtime only |
| Semantic | Read (opt., future) | **Quarantined** | RAG not implemented in 4A |
| Procedural | Read (opt., future) | Trusted only when validated | Human-validated only |

Memory is interface-only in Phase 4A. No embeddings, no vector DB, no RAG. Memory may never
override the Digital Twin, and memory writes are append-only and cannot write audit logs.

---

## 11. Observability / AI trace (§19)

Each reasoning run records (append-only):

```
AiRunTrace
  run_id                ULID
  trace_id              ULID
  mission_id            ULID
  agent_id              str
  model_id              str
  model_version         str
  prompt_version        str          # template/schema version
  context_version       str
  input_state_version   int
  tool_calls            list[ToolCallTrace]   # name, args(hash), status, latency, output_ref
  tool_results_ref      list[ULID]
  decision_proposal     DecisionProposal | null
  validation_result     enum
  safety_result         enum | null           # filled by the gate
  latency_ms            int
  token_usage           {in, out}
  failure_state         enum | null
  final_outcome         enum[PROPOSED, REFUSED, FALLBACK, ABORTED]
```

**Prohibitions:** no secrets, no API keys, no raw chain-of-thought. Traces contain structured
facts and references, never hidden reasoning dumps ([`SECURITY.md`](SECURITY.md) §3.5).

---

## 12. Compatibility with the future team (§22)

To become one member of a Phase 5 team without redesign, the agent must remain consistent with
[`AGENT_CONTRACT.md`](AGENT_CONTRACT.md): same `AgentCard`, `AgentTask`, `AgentResult`,
capability-ID scheme, and message kinds (`REQUEST`, `RESPONSE`, `PROPOSAL`, `CRITIQUE`,
`HANDSHAKE`, etc.). AI-specific fields are additive. Trace linkage uses the shared `trace_id`.

---

## 13. Agent acceptance checklist (for later phases)

- [ ] `AgentCard` is a superset of the Phase 0 contract; `risk_ceiling = READ`.
- [ ] `can_execute = false` and not model-settable.
- [ ] Input context is provenance-complete, with explicit omissions.
- [ ] Output validates against `DecisionProposal`; claims are epistemically labelled.
- [ ] Reasoning loop is bounded with deterministic fallback.
- [ ] Refusal-on-insufficient-evidence is implemented and reachable.
- [ ] AI trace is append-only and secret-free.
- [ ] No import from `app/ai/*` into any Phase 1–3 package.
