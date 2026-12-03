# ORBIT-X Agent Contract

Status: **Phase 0 — Contract specification only. No implementation.**

This document defines the formal contract for two distinct kinds of actors:

1. **Agents** — specialized workers with explicit roles and capabilities.
2. **The Meta-Agent** — the orchestrator of team formation and mission-level reasoning.

Both are bound by the same rule: **they propose; they never execute.** Execution goes through
the pipeline defined in [`SAFETY.md`](SAFETY.md).

---

## 1. Design principles

1. **Structured I/O only.** Agents communicate via typed, schema-validated messages — never
   through arbitrary strings.
2. **Explicit identity and capability.** Every agent advertises what it can do, with what
   permissions, and under what constraints.
3. **Deterministic orchestration, probabilistic reasoning.** Reasoning inside an agent may be
   non-deterministic (LLM), but the container that runs it, the registry that maps capabilities,
   and the gates around it are deterministic.
4. **Least privilege.** An agent may only use tools it was granted; a tool may only be invoked
   with arguments valid under its schema and permissions.
5. **Every result is a first-class, typed value** with confidence, status, and trace linkage.

---

## 2. Agent identity (AgentCard)

Every agent carries a machine-readable identity and metadata, addressing the requirement that
"every agent has explicit identity, role, capabilities, tools, permissions, constraints, memory
access, model configuration, confidence, and status."

| Field | Type | Meaning |
| --- | --- | --- |
| `agent_id` | ULID | Stable unique ID |
| `name` | str | Human-readable name (unique per registry) |
| `role` | str | What the agent is for (e.g., "orbit state manager") |
| `description` | str | Free-text behavior summary for humans and model routing |
| `capabilities` | list[CapabilityID] | Advertised capability IDs (see §3) |
| `allowed_tools` | list[ToolID] | Tools this agent may invoke (subset of granted) |
| `permissions` | Permissions | Tool scopes + read/write memory scopes + risk ceiling |
| `constraints` | Constraints | E.g., max concurrent tasks, max tool calls/task, no parallel write |
| `memory_access` | MemoryAccess | Explicit read/write scopes over memory tiers |
| `model_config` | ModelConfig | Model, provider, temperature, context budget, router hints |
| `confidence` | float [0,1] | Agent's self-reported confidence in its last/current result |
| `status` | enum[INACTIVE, ACTIVE, BUSY, ERROR, DRAINING] | Lifecycle status |
| `health` | enum[HEALTHY, DEGRADED, UNHEALTHY] | Runtime health for router/team decisions |
| `metadata` | dict | Version, created_by, tags (reserved, kept minimal) |

---

## 3. Capability registry

A capability is a **named, typed unit of expertise** — independent of any concrete agent.

```
CapabilityID        e.g. "orbit_propagation"
requires_tools      ["propagate_orbit", "get_spacecraft_state"]
inputs              JSONSchema
outputs             JSONSchema
```

- The **Team Formation Engine** maps `CapabilityRequirementSet → AgentRoster` deterministically.
- An agent may own several capabilities; a capability may be offered by several agents
  (enabling later comparisons/backup).
- Capability IDs are stable and versioned (`orbit_propagation@1`).

---

## 4. Messages between agents

```
AgentMessage
  message_id     ULID
  trace_id       ULID          # whole-mission trace
  parent_span_id ULID | null
  sender         AgentID | SYSTEM
  receiver       AgentID | TeamFormation | MetaAgent | Verifier | null(broadcast)
  kind           enum[REQUEST, RESPONSE, PROPOSAL, CRITIQUE, REQUEST_INFO,
                     HANDSHAKE, HANDSOFF, CANCELLATION, ERROR]
  payload        TypedObject   # schema per kind
  confidence     float [0,1] | null
  timestamp      ISO-8601 UTC
```

Handoff is an explicit message kind (`HANDSOFF`) transferring responsibility for a task,
carrying the current context summary. Cancellation is a first-class message and must be
acknowledged.

---

## 5. Task and result contract

### 5.1 AgentTask (input)

```
AgentTask
  task_id      ULID
  mission_id   ULID
  agent_id     AgentID
  kind         enum[TASK, ANALYSIS, PROPOSAL, CRITIQUE, RECOVERY_PLAN]
  goal         str            # concise objective (for the model)
  context      ContextRef[]   # typed refs: state snapshots, events, memory refs
  constraints  Constraints    # deadlines, budgets, safety ceilings
  requires     CapabilityID[]
  created_at   ISO-8601 UTC
```

### 5.2 AgentResult (output)

```
AgentResult
  result_id     ULID
  task_id       ULID
  agent_id      AgentID
  status        enum[SUCCEEDED, FAILED, PARTIAL, ABORTED, TIMED_OUT, CANCELLED]
  outputs       list[TypedOutput]   # structured, schema-validated
  proposed_actions   list[ProposedAction] | []   # if the task may propose actions
  confidence    float [0,1] | null
  summary       str | null          # short, human-readable rationale (never a data channel)
  error         Error | null        # structured error, machine-readable
  usage         Usage               # model calls, tokens, latency, cost estimates
  trace_span_id ULID
  completed_at  ISO-8601 UTC
```

`ProposedAction` is defined in [`SAFETY.md`](SAFETY.md#1-proposed-action-contract) and
[`DATA_MODEL.md`](DATA_MODEL.md). It is the **only** way an agent requests a state change.

---

## 6. Execution semantics

The Agent Runtime must support:

| Capability | Semantics |
| --- | --- |
| Synchronous execution | `run(task) -> AgentResult` |
| Asynchronous execution | `submit(task) -> task_id`, later `await result` |
| Parallel agents | Task-graph fan-out with bounded concurrency and shared state snapshots |
| Handoff | `HANDSOFF` message transfers responsibility with typed context |
| Activation/deactivation | Team Formation Engine calls `activate(agent)` / `deactivate(agent)`; deactivation is graceful (drains in-flight tasks, rejects new ones) |
| Cancellation | `CANCELLATION` message; best-effort with acknowledgement; never cancels an already-executing action in the trusted plane (that requires its own abort semantics) |
| Timeouts | Per-task deadline; on expiry the task is `TIMED_OUT` and the orchestrator decides replan |
| Retries | Policy-configurable (max attempts, backoff); retries never re-run state-changing effects (they are idempotency-safe by construction because effects only happen after the gate) |
| Confidence | Each result carries confidence; low-confidence results are routed to the Critic or re-planning |
| Structured results | All outputs validate against the task's output schema before acceptance |

---

## 7. Meta-Agent contract

The Meta-Agent is the mission-level reasoner. It is **not** a privileged agent: it has no
direct execution authority and must pass through the same gates.

### 7.1 Responsibilities

- Understand mission requirements (from `MissionGoal`, see [`DATA_MODEL.md`](DATA_MODEL.md)).
- Inspect spacecraft state (read-only snapshots).
- Determine the required **capability set**.
- Request team formation (via Team Formation Engine).
- Select agents and tools consistent with capability mapping.
- Identify **missing expertise** (capability gaps → escalate or degrade gracefully).
- Trigger team reformation when conditions change.
- Monitor mission-level progress against the plan.
- Initiate replanning when the current plan is infeasible or conditions change.

### 7.2 Meta-Agent input (MetaTask)

```
MetaTask
  meta_task_id   ULID
  mission_id     ULID
  goal           MissionGoal | null
  state_snapshot StateRef        # read-only snapshot
  context        ContextRef[]    # recent events, memory refs
  mode           enum[INITIAL_ANALYSIS, REANALYSIS, REPLAN]
  reason         str | null      # why this analysis was triggered
  constraints    Constraints
```

### 7.3 Meta-Agent output (MetaResult)

```
MetaResult
  meta_task_id        ULID
  status              enum[SUCCEEDED, GAP_DETECTED, FAILED, DEGRADED]
  capability_set      CapabilityRequirementSet   # the core decision
  team_formation_request TeamFormationRequest | null
  mission_plan_ref    PlanRef | null             # if a plan was produced
  monitor_criteria    MonitorCriterion[]         # thresholds to watch (ephemeris of intent)
  confidence          float [0,1] | null
  rationale           str | null
  trace_span_id       ULID
```

### 7.4 Team formation request

```
TeamFormationRequest
  request_id      ULID
  mission_id      ULID
  capabilities    CapabilityRequirementSet   # capability IDs + priority + urgency
  constraints     Constraints                # resource budget, latency budget
  priority        enum[LOW, NORMAL, HIGH, CRITICAL]
  requested_by    MetaAgentID
```

The **Team Formation Engine** resolves this deterministically to:

```
AgentRoster
  roster_id     ULID
  mission_id    ULID
  agents        list[AgentAssignment]   # agent_id, role_in_team, priority, budget
  formed_from   CapabilityRequirementSet
  created_at    ISO-8601 UTC
  revision       int
```

### 7.5 Agent selection criteria

Selection is by capability coverage, then constrained by:

1. Availability (`status` active/healthy).
2. Permission compatibility (agent can perform all required tool ops).
3. Resource budget (max agents, max concurrent model calls, VRAM/RAM guard).
4. Task-specific constraints (deadline, latency class).
5. Deterministic tie-break (registry order + stable ID hash) so the outcome is reproducible.

### 7.6 Agent deactivation criteria

- Capability no longer required for current mission phase.
- Resource budget pressure.
- Health degradation (`UNHEALTHY`) or repeated timeout/failure budget exhaustion.
- Mission completed or failed (roster torn down).

### 7.7 Replanning trigger

Any of:
- `ANOMALY_DETECTED` (telemetry threshold crossed).
- Plan becomes infeasible (verification failure, `PLAN_REJECTED`, timeouts).
- Mission goal changes (operator input).
- Confidence collapse across active agents.

### 7.8 Confidence representation

Confidence is `float [0,1]` attached to results, proposals, and MetaResults. It is
self-reported by the model layer and **never** a substitute for verification. Confidence
calibration is itself a research metric (see [`RESEARCH.md`](RESEARCH.md)).

### 7.9 Failure handling

- Capability gap → emit `GAP_DETECTED`, degrade the mission plan (drop non-critical goals) and
  alert; never guess with the wrong agent.
- Model failure → retry within budget, then fall back to a smaller local model, then
  `DEGRADED` with reduced plan scope; safety-relevant reasoning never runs without a model —
  it fails closed.
- Repeated MetaAgent failure → `MISSION_FAILED` (or safe hold) with full trace.

---

## 8. The Critic / Verifier agent

A special role that reviews plans and proposals independently. The Verifier is:

- Given the plan, the current state, and the proposal.
- Expected to output a structured verdict: `APPROVED | REJECTED | NEEDS_REVISION` plus typed
  reasons, and optionally a counter-proposal.
- Never executes anything.

The Verification Layer (§3.12 of [`ARCHITECTURE.md`](ARCHITECTURE.md)) runs deterministic
checks; the Critic agent supplies semantic review. Both must pass for execution.

---

## 9. V0.1 seed roster (specified, not implemented)

| Agent | Capabilities | Allowed tools (subset) |
| --- | --- | --- |
| Mission Agent | goal interpretation, mission state tracking | get_spacecraft_state, check_target_visibility, simulate_action, validate_action |
| Orbit Agent | orbit propagation, visibility | propagate_orbit, get_spacecraft_state |
| Power Agent | power budgeting, solar generation, battery | calculate_power, get_spacecraft_state |

Later capability expansions (fault scenarios): Telemetry, Fault Diagnosis, Recovery, Safety,
Critic, Simulation, Communication, Attitude, Payload, Constellation Coordinator, Resource
Optimizer, Collision Avoidance. These are capability IDs only in Phase 0 — no agents are
implemented.
