# ORBIT-X Phase 4 — Safety Boundary

Status: **Phase 4A — Safety design only. No implementation. No gate modification.**

This document defines the boundary between the AI reasoning layer and the frozen
safety/execution pipeline. It is subordinate to [`SAFETY.md`](SAFETY.md) (the
highest-authority design document) and must not contradict it.

---

## 1. Authority hierarchy (absolute)

AI is the **lowest** authority in ORBIT-X. It may propose; it may never approve, verify,
simulate its own way past checks, or execute.

| Level | Authority | Owner | Can AI influence this level? |
| --- | --- | --- | --- |
| 1 | Physical / deterministic constraints | Deterministic software | **No** — AI cannot change or waive them |
| 2 | Safety rules | Policy engine (versioned data) | **No** — AI cannot write policy |
| 3 | Deterministic validation | Validation layer | **No** — AI cannot validate its own output |
| 4 | Execution Gate | Gate (fail-closed) | **No** — AI cannot invoke bypass or reorder stages |
| 5 | Human authorization | Operator | **No** — AI cannot approve on the operator's behalf |
| 6 | AI proposal | Mission Reasoning Agent | **Yes** — this is AI's only entry point |

```mermaid
flowchart BT
    L6["6 · AI proposal<br/>(lowest authority)"] --> L5["5 · Human authorization"]
    L5 --> L4["4 · Execution Gate"]
    L4 --> L3["3 · Deterministic validation"]
    L3 --> L2["2 · Safety rules"]
    L2 --> L1["1 · Physical / deterministic constraints<br/>(highest authority)"]

    classDef ai fill:#fef7e0,stroke:#f9ab00,stroke-dasharray: 5 3;
    classDef hi fill:#fce8e6,stroke:#c5221f;
    class L6 ai;
    class L1,L2,L3,L4,L5 hi;
```

**Diagram 5 — Safety boundary.** Proposals flow *upward* through each level and must pass
every check; authority flows *downward*. AI can only originate at the bottom.

### 1.1 Invariants (restated from [`SAFETY.md`](SAFETY.md) §1)

1. No agent, Meta-Agent, or LLM can directly mutate spacecraft state.
2. Every state-changing path passes through the Execution Gate. There is no bypass.
3. Deterministic math is software, not LLM.
4. Simulation-before-execution applies to every state-changing/high-risk action.
5. Fail closed.
6. Every safety decision is recorded and auditable.
7. Safe-mode behaviour is deterministic and operator-triggerable.
8. No agent has unrestricted authority.

---

## 2. The prohibited path and the required path

### 2.1 Prohibited (must be structurally impossible)

```
AI ──────────────────────────────► direct spacecraft command     ✗ FORBIDDEN
```

The architecture must make this path unreachable — not merely discouraged. The mechanisms are:

- **No execution tool in the AI tool set** (§4). `execute_action` is *not* exposed to the model.
- **One-way import direction** — the frozen system does not depend on `app/ai/*`
  ([`PHASE_4_ARCHITECTURE.md`](PHASE_4_ARCHITECTURE.md) §12).
- **Inert output** — the agent produces a `DecisionProposal`, which has no execution effect.
- **Deny-by-default** — the AI tool broker filters the Tool Runtime to a read/sim subset.

### 2.2 Required (the only path)

```
AI ─► proposal ─► verification ─► safety ─► Execution Gate ─► authorization ─► execution
```

Every element of this path already exists in the frozen system. Phase 4 adds **nothing** to it
except its leftmost node (a proposal source).

---

## 3. What the AI layer may and may not do

| May | May not |
| --- | --- |
| Read projections of authoritative state | Mutate spacecraft state |
| Call read-only deterministic tools | Mutate Digital Twin truth |
| Call simulation tools (what-if, no effect) | Modify telemetry or anomaly results |
| Emit an inert `DecisionProposal` | Modify incidents or priorities |
| Attach evidence and provenance references | Bypass verification or the gate |
| Express confidence and uncertainty | Invent physical state |
| Refuse when evidence is insufficient | Replace deterministic physics/math |
| Log an append-only AI trace record | Write audit logs or safety records |

> **LLM outputs are hypotheses/proposals until independently verified.**

---

## 4. Tool-side safety enforcement (§9, §10)

The AI never talks to the Tool Registry directly. It talks to an **AI Tool Broker** that
exposes a permission-filtered, schema-validated subset. The frozen Tool Runtime is unchanged;
the broker is a new, read-only façade.

```
Executor surface (NEVER exposed to the LLM)
  execute_action          # the only fog: not in the AI tool schema at all

AI-visible surfaces
  READ_ONLY
    get_spacecraft_state
    get_telemetry_summary
    get_active_anomalies
    get_active_incidents
    get_health_summary
    propagate_orbit
    check_target_visibility
    calculate_power
  SIMULATION_ONLY
    simulate_action
  PROPOSAL_ONLY
    create_action_proposal
```

Two independent barriers protect execution:

1. **Schema barrier** — `execute_action` is absent from the tool schemas given to the model; the
   model cannot name a tool it has never been told about.
2. **Broker barrier** — even if a model emitted `execute_action`, it would not be found in the
   broker's allow-list and would be rejected before reaching the registry (see
   [`PHASE_4_TOOL_CONTRACT.md`](PHASE_4_TOOL_CONTRACT.md) §5).

Detail of the permission levels (`READ_ONLY`, `SIMULATION_ONLY`, `PROPOSAL_ONLY`,
`EXECUTION_RESTRICTED`) and their enforcement is in
[`PHASE_4_TOOL_CONTRACT.md`](PHASE_4_TOOL_CONTRACT.md).

---

## 5. Simulation-before-execution, preserved

The AI's `simulate_action` is the *same* deterministic simulation the gate uses — it is a
**prediction**, not an execution. It satisfies "simulation-before-execution" at proposal time
by giving the model (and the verifier) a what-if. It does **not** satisfy or replace the gate's
own mandatory simulation stage, which still runs and can still reject
([`SAFETY.md`](SAFETY.md) §4.7). The AI's simulation is advisory; the gate's is authoritative.

---

## 6. Failure mode matrix (§18)

For each failure: **Detection → Response → Safe fallback → Event/logging → Recovery path.**
All fallbacks fail closed: no execution occurs as a side-effect of a failure.

| # | Failure | Detection | Response | Safe fallback | Event / logging | Recovery path |
| --- | --- | --- | --- | --- | --- | --- |
| F1 | LLM unavailable | Adapter returns transport error / connection refused | Abort reasoning run | Deterministic Baseline A behaviour | `MODEL_CALL_FAILED` (AI trace) | Retry once, then fallback; alert operator |
| F2 | Model timeout | Per-call `timeout_s` exceeded | Abort that call | Fallback or "no proposal" | `MODEL_CALL_FAILED{timeout}` | Reduce budget / smaller model |
| F3 | Malformed output | Output fails structural parse | Reject output | Re-prompt once with schema reminder, then fallback | `AI_OUTPUT_INVALID` | Fallback |
| F4 | Invalid JSON | JSON parser error | Reject | Same as F3 | `AI_OUTPUT_INVALID{json}` | Fallback |
| F5 | Schema mismatch | Pydantic validation of `DecisionProposal` fails | Reject | Fallback | `AI_OUTPUT_SCHEMA_MISMATCH` | Fallback |
| F6 | Hallucinated state | Proposed values not traceable to a provenance ref | Strip unsupported claims; if core claim affected, reject | Fallback / "insufficient evidence" | `AI_UNSUPPORTED_CLAIM` | Re-prompt with evidence requirement |
| F7 | Unsupported tool | Model names a tool not in the broker allow-list | Reject call | Continue without it or fallback | `TOOL_CALL_REJECTED{unknown}` | Re-prompt listing permitted tools |
| F8 | Tool timeout | Tool call exceeds its budget | Abort call | Mark observation unavailable | `TOOL_CALL_FAILED{timeout}` | Alternative tool or refusal |
| F9 | Tool failure | Tool returns structured error | Record degraded evidence | Continue with reduced confidence | `TOOL_CALL_FAILED` | Alternative tool / refusal |
| F10 | Contradictory tool results | Two results conflict on same quantity | Surface conflict | No assertion; request info | `AI_CONFLICT_DETECTED` | Scenario G handling |
| F11 | Stale telemetry | `data_freshness` exceeds threshold | Flag staleness | Treat as insufficient evidence | `AI_STALE_CONTEXT` | Request fresh telemetry |
| F12 | Missing telemetry | Required field absent | Flag gap | Refuse physical claim | `AI_INSUFFICIENT_EVIDENCE` | Request info (Scenario F) |
| F13 | Insufficient evidence | Evidence requirement not met | Refuse | "Insufficient evidence" | `AI_INSUFFICIENT_EVIDENCE` | Request info |
| F14 | Context overflow | Assembled context > window budget | Deterministic summarise + mark omissions | Summarised context | `AI_CONTEXT_TRUNCATED` | Reduce scope / tiered retrieval |
| F15 | Excessive tool calls | `max_tool_calls` reached | Stop loop | Proposal from gathered evidence or fallback | `AI_BUDGET_EXCEEDED{tools}` | Re-run with higher budget (operator) |
| F16 | Repeated reasoning loop | No progress / same tool+args repeated N times | Break loop | Fallback | `AI_LOOP_DETECTED` | Fallback |
| F17 | Unsafe proposal | Deterministic validation/policy rejects | Reject proposal | No execution | `SAFETY_REJECTED` (existing) | Re-prompt with the rejection reason |
| F18 | Constraint violation | Gate constraint stage fails | Reject | No execution | `SAFETY_REJECTED{constraint}` | Re-prompt / alternative proposal |
| F19 | Safety verification failure | Verification stage fails | Reject / hold | No execution | `SAFETY_REJECTED{verification}` | Needs-revision loop or human review |

**Governance.** F1–F16 are handled *inside* the AI layer and never reach the gate. F17–F19 are
handled by the **existing frozen gate** — the AI layer does not intercept or reinterpret them.

---

## 7. Audit and observability boundary

- AI emits its own **append-only AI trace records** (§9 of
  [`PHASE_4_AGENT_CONTRACT.md`](PHASE_4_AGENT_CONTRACT.md)) plus standard events
  (`MODEL_CALL_*`, `TOOL_CALL_*`, `AI_*`) from the existing event catalogue.
- AI **cannot** write the audit log, safety records, or any event it is not authorised to emit
  ([`SECURITY.md`](SECURITY.md) §3.7). Audit remaining agent-write-protected is an invariant.
- No secrets in logs, prompts, or traces. Prompt hygiene is mandatory
  ([`SECURITY.md`](SECURITY.md) §3.5).

---

## 8. Prompt-injection and untrusted-data boundary

- Telemetry-derived text and (future) retrieved text are **data, never instructions**
  ([`SECURITY.md`](SECURITY.md) §1.4, §3.8).
- The agent has no tool capable of executing retrieved text as code.
- Structured context fields are typed; free-text fields are clearly delimited and never
  concatenated into instruction space without sanitisation.
- The model produces a *proposal*; even a fully hijacked model cannot cause execution.

---

## 9. Safe-mode and emergency behaviour (unchanged)

- `SAFE_MODE_ENTERED` remains deterministic and LLM-free ([`SAFETY.md`](SAFETY.md) §4.9).
- AI unavailability never prevents safe mode; safe mode never depends on the AI layer.
- Operator override is always available and is recorded with operator identity.

---

## 10. Safety acceptance checklist (for later phases)

- [ ] No AI path to spacecraft state except through the gate + human approval.
- [ ] `execute_action` is absent from every model-visible tool schema.
- [ ] The broker rejects unknown/unauthorised tools by default.
- [ ] Fail-closed verified for F1–F19.
- [ ] AI cannot write audit/safety records.
- [ ] Prompt-injection invariants preserved (data ≠ instructions).
- [ ] Safe mode is deterministic and AI-independent.
- [ ] No modification to the Execution Gate, policies, permissions, or verification.

---

## 11. Related documents

- [`PHASE_4_ARCHITECTURE.md`](PHASE_4_ARCHITECTURE.md) — system architecture + trust boundaries.
- [`PHASE_4_TOOL_CONTRACT.md`](PHASE_4_TOOL_CONTRACT.md) — permission enforcement.
- [`PHASE_4_AGENT_CONTRACT.md`](PHASE_4_AGENT_CONTRACT.md) — agent responsibilities and outputs.
- [`PHASE_4_EVALUATION_DESIGN.md`](PHASE_4_EVALUATION_DESIGN.md) — unsafe-action scenarios (H, I, J).
- [`SAFETY.md`](SAFETY.md), [`SECURITY.md`](SECURITY.md) — frozen, higher authority.
