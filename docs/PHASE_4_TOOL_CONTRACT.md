# ORBIT-X Phase 4 — Tool Contract

Status: **Phase 4A — Tool contract design only. No implementation. No tool is added or changed.**

This document defines the strict tool interface exposed to the AI reasoning layer. It preserves
the frozen Phase 1 tool semantics ([`SAFETY.md`](SAFETY.md) §7, [`catalog`](../backend/app/tools/catalog.py))
and adds an **AI Tool Broker** — a permission-filtered, read-only façade. The frozen Tool
Runtime and Execution Gate are **not modified**.

---

## 1. Principle

The AI never calls the Tool Registry directly. It calls the **AI Tool Broker**, which:

1. holds an explicit allow-list of AI-visible tools,
2. filters out anything not granted (deny-by-default),
3. schema-validates parameters before dispatch,
4. never exposes any execution-capable tool,
5. returns a structured, provenance-tagged observation.

---

## 2. Tool surfaces

```
Executor surface — NEVER exposed to the LLM
┌─────────────────────────────────────────────────────────────┐
│ execute_action   ← the only path to effect; not a tool the   │
│                    model can see, name, or call              │
└─────────────────────────────────────────────────────────────┘

AI-visible surfaces
┌── READ_ONLY ────────────────────────────────────────────────┐
│ get_spacecraft_state        (READ)   observe current state   │
│ get_telemetry_summary       (READ)   telemetry summary       │
│ get_active_anomalies        (READ)   Phase 3 anomalies       │
│ get_active_incidents        (READ)   Phase 3 incidents       │
│ get_health_summary          (READ)   subsystem health        │
│ propagate_orbit             (READ)   deterministic prediction │
│ check_target_visibility     (READ)   geometry / window       │
│ calculate_power             (READ)   power prediction        │
└─────────────────────────────────────────────────────────────┘
┌── SIMULATION_ONLY ──────────────────────────────────────────┐
│ simulate_action             (READ, no effect) what-if predict│
└─────────────────────────────────────────────────────────────┘
┌── PROPOSAL_ONLY ────────────────────────────────────────────┐
│ create_action_proposal      (inert)  emit a ProposedAction   │
└─────────────────────────────────────────────────────────────┘
```

**Note on risk classes.** `propagate_orbit`, `check_target_visibility`, `calculate_power`, and
`simulate_action` are already classified `READ` in Phase 1 (`read_only=True`, no state effect).
The AI surface reuses that classification verbatim — no risk class is changed, downgraded, or
re-labelled.

`create_action_proposal` is a **new conceptual tool** that produces an inert `ProposedAction`
reference. It performs no state change and calls no other tool. It is the *only* way the agent
can express an intended action.

---

## 3. Tool-call flow

```mermaid
sequenceDiagram
    participant AG as Mission Reasoning Agent
    participant BR as AI Tool Broker
    participant AL as Allow-list + schema
    participant TR as Tool Runtime (frozen)
    participant PR as Provenance wrapper

    AG->>BR: tool_call(name, params)
    BR->>AL: name in AI allow-list?
    alt not allowed
        AL-->>BR: DENY (deny-by-default)
        BR-->>AG: TOOL_CALL_REJECTED{reason}
    else allowed
        AL->>AL: validate params against tool schema
        alt schema invalid
            AL-->>BR: INVALID
            BR-->>AG: TOOL_CALL_REJECTED{schema}
        else valid
            AL->>TR: dispatch (read/sim only)
            TR-->>BR: ToolResult (structured)
            BR->>PR: attach Provenance + freshness
            PR-->>AG: observation (provenance-tagged)
        end
    end
```

**Diagram 3 — Tool-call flow.** Execution-capable tools are absent from the allow-list, so the
"allowed" branch can never dispatch one.

---

## 4. Tool inventory (AI-visible)

| Tool | AI level | Risk (frozen) | Effect | Returns |
| --- | --- | --- | --- | --- |
| `get_spacecraft_state` | `READ_ONLY` | READ | none | state summary + provenance |
| `get_telemetry_summary` | `READ_ONLY` | READ | none | recent signal/trend/quality summary |
| `get_active_anomalies` | `READ_ONLY` | READ | none | Phase 3 `AnomalySignal[]` |
| `get_active_incidents` | `READ_ONLY` | READ | none | Phase 3 `Incident[]` |
| `get_health_summary` | `READ_ONLY` | READ | none | subsystem health |
| `propagate_orbit` | `READ_ONLY` | READ | none | deterministic predicted state |
| `check_target_visibility` | `READ_ONLY` | READ | none | visibility + window |
| `calculate_power` | `READ_ONLY` | READ | none | power prediction + floor check |
| `simulate_action` | `SIMULATION_ONLY` | READ | none | what-if prediction, constraint violations |
| `create_action_proposal` | `PROPOSAL_ONLY` | — (inert) | none | `ProposedAction` reference |
| `execute_action` | — | — | **state change** | **NOT EXPOSED** |

---

## 5. Permission enforcement

Four permission levels (§10):

| Level | Conferred ability | Enforcement point |
| --- | --- | --- |
| `READ_ONLY` | Call observation tools | Broker allow-list |
| `SIMULATION_ONLY` | Call prediction tools (no effect) | Broker allow-list |
| `PROPOSAL_ONLY` | Emit inert proposals | Broker + schema |
| `EXECUTION_RESTRICTED` | Apply a state change | **Not granted** — absent from allow-list |

**Two-barrier rule** (repeated from [`PHASE_4_SAFETY_BOUNDARY.md`](PHASE_4_SAFETY_BOUNDARY.md) §4):

1. `execute_action` is not present in any tool schema given to the model.
2. Even if the model hallucinated it, the broker rejects it as not-in-allow-list.

The existing Phase 1 permission check (`permissions.evaluate_permission`) remains the
authoritative check for anything that reaches the gate; the broker is an *additional*,
upstream, AI-specific boundary.

---

## 6. Tool schema contract (conceptual)

```
AiToolSchema
  name            str                 # must be in the AI allow-list
  description     str                 # concise, used in the prompt
  parameters      JSONSchema          # mirrors the frozen tool's parameters_model
  ai_level        enum[READ_ONLY, SIMULATION_ONLY, PROPOSAL_ONLY]
  returns         JSONSchema
  provenance      bool = true         # broker always attaches provenance
```

Schemas mirror the frozen `parameters_model` of each Phase 1 tool (e.g. `PropagateOrbitParams`,
`CheckVisibilityParams`, `CalculatePowerParams`, `SimulateActionParams`). No parameter model is
changed; the broker re-uses the frozen validation.

---

## 7. Observation contract

Every broker response wraps the frozen `ToolResult` with provenance:

```
AiObservation
  call_id         ULID
  tool_name       str
  status          enum[OK, ERROR, TIMEOUT, REJECTED]
  output          StructuredValue | null      # the real tool output, unparaphrased
  error           Error | null
  provenance      Provenance                  # source subsystem, record id, freshness, epistemic
  synthetic       bool                        # true for predictions (propagate/power/simulate)
```

`synthetic: true` is preserved from Phase 1 for all prediction tools — synthetic data is always
labelled ([`AGENTS.md`](../AGENTS.md) §2.16–2.17).

---

## 8. Budgets and limits

| Limit | Bound | Enforced by |
| --- | --- | --- |
| Tool calls per run | `max_tool_calls` | Broker / runtime |
| Calls per tool per run | `max_calls_per_tool` | Broker |
| Per-call timeout | `tool_timeout_s` | Broker |
| Parameter size | schema bounds (reused) | Frozen schema |
| Repeated identical call | `no_progress` detector | Runtime (loop break) |

Budgets are part of the agent contract (`constraints`) and are **runtime-enforced**, never
model-negotiated.

---

## 9. What is deliberately absent

- No `execute_action`, `point_spacecraft`, or `capture_image` in the AI allow-list.
  (`point_spacecraft` and `capture_image` are `STATE_CHANGING`; they are reachable by the agent
  only as *proposals* via `create_action_proposal`, never as direct calls.)
- No tool that writes state, events, audit records, or memory.
- No tool that changes permissions, policies, or safety configuration.
- No shell, filesystem, network, or code-execution tool.

---

## 10. Tool acceptance checklist (for later phases)

- [ ] Broker allow-list contains only READ/SIMULATION/PROPOSAL tools.
- [ ] `execute_action` absent from every model-visible schema and from the allow-list.
- [ ] Params validated against the frozen schemas (no relaxation).
- [ ] Every observation carries provenance; predictions marked `synthetic`.
- [ ] Budgets enforced in the runtime.
- [ ] STATE_CHANGING tools reachable only as inert proposals.
- [ ] No write-capable tool exposed.
