# ORBIT-X Event Model

Status: **Phase 0 — Event architecture specification. No implementation.**

---

## 1. Purpose

ORBIT-X is event-driven internally where appropriate. The event stream is the observability
backbone: it makes every major autonomous decision observable and traceable, and it is the
mechanism through which the mission-control frontend receives real state. The event model is
also the substrate for the research trace that reproducibility requires.

Principles:

1. **Events are facts.** An event records that something happened; it is immutable once
   appended. No event rewrites another.
2. **Typed payloads.** Every event type has a schema. Consumers never parse prose.
3. **Ordered and traceable.** Events carry `trace_id`, sequence, and timestamp. Replay is
   deterministic within a trace.
4. **Append-only log.** The event store is the audit substrate; agents cannot write to it
   (see [`SECURITY.md`](SECURITY.md)).
5. **WebSocket-ready.** The same typed stream can be fanned out to the frontend later.

---

## 2. Event envelope

```
Event
  event_id      ULID
  trace_id      ULID            # one trace per mission run (see §7)
  sequence      int             # monotonic within (trace_id)
  type          EventType       # from catalog §4
  source        EventSource     # subsystem/component, e.g. {subsystem: "SAFETY", component: "gate"}
  mission_id    ULID | null
  severity      enum[INFO, WARNING, ERROR, CRITICAL]
  payload       TypedObject     # schema specific to EventType
  timestamp     ISO-8601 UTC
  schema_version int
```

Every field is required except `mission_id` (pre-mission events). `sequence` combined with
`trace_id` gives deterministic order for replay.

---

## 3. EventSource

Identifies the emitting component, mirroring subsystem names in
[`ARCHITECTURE.md`](ARCHITECTURE.md):

```
EventSource
  subsystem   enum[META_AGENT, TEAM_FORMATION, AGENT_RUNTIME, PLANNER, TOOL_RUNTIME,
                   MEMORY, RAG, SIMULATION, TELEMETRY, EVENT_SYSTEM, SAFETY, VERIFIER,
                   EXECUTION, EXPERIMENT, OBSERVABILITY, FRONTEND, OPERATOR]
  component   str     # free-form within the subsystem, e.g. "power_monitor"
```

---

## 4. Event catalog

The `payload` for each type is a typed object. Representative payload sketches are given.

### Mission lifecycle
| EventType | Payload sketch |
| --- | --- |
| `MISSION_STARTED` | `{mission_id, goal_ref, initial_state_ref, started_at}` |
| `MISSION_COMPLETED` | `{mission_id, final_state_ref, success_criteria_results, completed_at}` |
| `MISSION_FAILED` | `{mission_id, failure_code, reason_ref, trace_ref}` |
| `MISSION_ABORTED` | `{mission_id, abort_reason, human_requested: bool}` |
| `MISSION_PAUSED` | `{mission_id, reason}` |

### Telemetry & anomalies
| EventType | Payload sketch |
| --- | --- |
| `TELEMETRY_UPDATED` | `{telemetry_ref, source: SIMULATED\|REAL, changes}` |
| `ANOMALY_DETECTED` | `{anomaly_id, subsystem, threshold, value, severity, telemetry_ref}` |
| `FAULT_INJECTED` | `{fault_id, fault_type, severity, scenario_ref}` |

### Team formation & agents
| EventType | Payload sketch |
| --- | --- |
| `AGENT_ACTIVATED` | `{agent_id, roster_id, capability_ids, activated_at}` |
| `AGENT_DEACTIVATED` | `{agent_id, roster_id, reason, drained: bool}` |
| `AGENT_HANDOFF` | `{from_agent, to_agent, task_id, context_ref}` |
| `TEAM_FORMATION_REQUESTED` | `{request_id, capabilities, priority, requested_by}` |
| `TEAM_FORMED` | `{roster_id, agents: [{agent_id, role}]}` |

### Tasks & plans
| EventType | Payload sketch |
| --- | --- |
| `TASK_CREATED` | `{task_id, agent_id, kind, goal}` |
| `TASK_COMPLETED` | `{task_id, result_ref, status, confidence}` |
| `PLAN_CREATED` | `{plan_id, mission_id, goal_ref, actions_count}` |
| `PLAN_REJECTED` | `{plan_id, verifier_id, reason_code, critique_ref}` |
| `REPLAN_TRIGGERED` | `{plan_id, trigger, reason, reanalysis_ref}` |

### Simulation
| EventType | Payload sketch |
| --- | --- |
| `SIMULATION_STARTED` | `{simulation_id, initial_state_ref, seed, scenario_name}` |
| `SIMULATION_COMPLETED` | `{simulation_id, predicted_final_state_ref, steps}` |
| `SIMULATION_FAILED` | `{simulation_id, error}` |

### Safety & execution
| EventType | Payload sketch |
| --- | --- |
| `SAFETY_CHECK_STARTED` | `{check_id, action_id, kind}` |
| `SAFETY_APPROVED` | `{check_id, action_id, gate_ref}` |
| `SAFETY_REJECTED` | `{check_id, action_id, reason_code, detail}` |
| `COMMAND_PROPOSED` | `{action_id, tool_name, risk_class, proposing_agent, requires_human}` |
| `COMMAND_APPROVED_BY_HUMAN` | `{action_id, operator_id}` |
| `COMMAND_REJECTED_BY_HUMAN` | `{action_id, operator_id, reason}` |
| `COMMAND_EXECUTED` | `{action_id, executed_at, result_ref, observed_state_ref}` |
| `SAFE_MODE_ENTERED` | `{mission_id, trigger, active_actions_aborted}` |
| `SAFE_MODE_EXITED` | `{mission_id, reason}` |

### Recovery
| EventType | Payload sketch |
| --- | --- |
| `RECOVERY_STARTED` | `{recovery_plan_id, diagnosis_id, actions}` |
| `RECOVERY_COMPLETED` | `{recovery_plan_id, outcome, success_criteria_results}` |
| `RECOVERY_FAILED` | `{recovery_plan_id, failure_code}` |

### Model & tools
| EventType | Payload sketch |
| --- | --- |
| `MODEL_CALL_STARTED` | `{call_id, agent_id, model_ref, input_tokens_est}` |
| `MODEL_CALL_COMPLETED` | `{call_id, model_ref, latency_ms, tokens, cost_est}` |
| `MODEL_CALL_FAILED` | `{call_id, model_ref, error_code, fallback_used}` |
| `TOOL_CALL_STARTED` | `{call_id, tool_name, agent_id, risk_class}` |
| `TOOL_CALL_COMPLETED` | `{call_id, tool_name, status, latency_ms}` |
| `TOOL_CALL_REJECTED` | `{call_id, tool_name, reason_code}` |

### System & operator
| EventType | Payload sketch |
| --- | --- |
| `OPERATOR_OVERRIDE` | `{mission_id, command, operator_id, scope}` |
| `SYSTEM_HEALTH_CHANGED` | `{component, old, new}` |
| `EXPERIMENT_RUN_STARTED` / `EXPERIMENT_RUN_COMPLETED` | `{experiment_id, baseline, scenario_refs, run_meta}` |

The catalog is extensible: new types are added with a schema and a version bump; consumers
must ignore unknown types (forward compatibility).

---

## 5. Delivery semantics

- **At-least-once** delivery with `event_id` deduplication on consumers (idempotent processing).
- **Ordering:** per `trace_id` via `sequence`. Cross-trace ordering is by `timestamp` and is
  best-effort.
- **Persistence:** events are persisted in PostgreSQL (append-only) before fan-out. Redis is
  only considered later for ephemeral pub/sub fan-out if a measured need exists — never as the
  store of record.
- **Fan-out:** a WebSocket hub streams serialized `Event` objects to the frontend. The frontend
  renders only real events; no fabricated UI animations pretend to be backend activity.

---

## 6. Event lifecycle example (V0.1 low-battery scenario)

```
MISSION_STARTED
TEAM_FORMATION_REQUESTED {Mission, Orbit, Power}
AGENT_ACTIVATED ×3
PLAN_CREATED
TELEMETRY_UPDATED (battery_soc = 0.79)
...
TELEMETRY_UPDATED (battery_soc = 0.62)
ANOMALY_DETECTED (battery below operational threshold)
REPLAN_TRIGGERED
TEAM_FORMATION_REQUESTED {+ Fault Diagnosis, Recovery, Safety, Simulation, Critic}
AGENT_ACTIVATED ×5, AGENT_DEACTIVATED ×0 (existing remain, new join)
SIMULATION_STARTED (recovery options)
SIMULATION_COMPLETED
COMMAND_PROPOSED (reduce payload load)
SAFETY_CHECK_STARTED → SAFETY_APPROVED
COMMAND_EXECUTED
RECOVERY_STARTED
...
RECOVERY_COMPLETED
MISSION_COMPLETED
```

---

## 7. Relationship to tracing

Events and traces are complementary:

- **Trace** = structured hierarchy of spans (run → tasks → tool calls) with IDs and timings.
- **Event** = typed business facts that are the audit record.
- Both share `trace_id`; the event stream is a projection of trace-relevant facts.
- The Experiment Harness can reconstruct a full mission run from events + traces + config,
  satisfying reproducibility ([`RESEARCH.md`](RESEARCH.md)).
