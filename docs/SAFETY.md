# ORBIT-X Safety Architecture

Status: **Phase 0 — Safety contract specification. No implementation.**

**Document precedence: this document is the highest-authority design document in the repo
(per [`AGENTS.md`](../AGENTS.md) precedence order).** Nothing may contradict it.

---

## 1. Safety invariants (non-negotiable)

1. No agent, Meta-Agent, or LLM can directly mutate spacecraft state.
2. Every state-changing path passes through the **Execution Gate**. There is no bypass.
3. Deterministic math (safety limits, command validation, physical checks) is software, not LLM.
4. Simulation-before-execution applies to every state-changing or high-risk action.
5. Fail closed: if safety, simulation, or verification is unavailable, no state change executes.
6. Every safety decision is recorded, auditable, and traceable to an event.
7. Emergency/safe-mode behavior is deterministic and can always be triggered by an operator.
8. No agent has unrestricted authority; permissions and risk ceilings are explicit.

---

## 2. ProposedAction contract

The only vehicle by which an agent requests a state change:

```
ProposedAction
  action_id            ULID
  mission_id           ULID
  proposing_agent      AgentID
  tool_name            str
  arguments            TypedArguments
  intent               str          # human-readable justification (audit + model rationale)
  risk_class           enum[READ, STATE_CHANGING, HIGH_RISK]
  requires_human_approval bool
  deadline             ISO-8601 UTC ?
  trace_span_id        ULID
```

A `ProposedAction` is inert. It becomes an `Action` only after the gate approves it.

---

## 3. The Execution Gate pipeline

```
ProposedAction
      │
      ▼
1 SCHEMA VALIDATION      arguments validate against tool input_schema
      │
      ▼
2 PERMISSION CHECK       proposing agent is authorized for tool_name + risk_class
      │
      ▼
3 CONSTRAINT VALIDATION  mission/agent constraints (budgets, deadlines, envelope)
      │
      ▼
4 SAFETY POLICY          policy engine: rules, forbidden actions, risk ceilings
      │
      ▼
5 SIMULATION             what-if prediction required for STATE_CHANGING / HIGH_RISK
      │
      ▼
6 VERIFICATION           deterministic + critic checks: correctness, effectiveness,
                         consistency with plan
      │
      ▼
7 HUMAN APPROVAL         required when policy or risk class demands it
      │
      ▼
8 EXECUTION              applied to simulator actuator (never live vehicle in
                        Milestones 0–5 — research phases only)
      │
      ▼
   AUDIT + EVENT + OBSERVED STATE
```

Each step emits an event (`SAFETY_CHECK_STARTED`, `SAFETY_APPROVED` /
`SAFETY_REJECTED`, `COMMAND_PROPOSED`, `COMMAND_EXECUTED`). The full `GateResult` is
persisted with the `Action` ([`DATA_MODEL.md`](DATA_MODEL.md#218-action)).

---

## 4. Core concepts

### 4.1 Safety constraints
Structured limits on state and operations, e.g.:
- `battery_soc >= 0.30` (operational floor)
- `battery_soc >= 0.15` (safe-mode floor, hard)
- `bus_temperature_K <= 320`
- `attitude_rate <= max_slew_rate`
- `max_consumable_budget_Ws per phase`
- `no_imaging_below_power_floor`

Constraints are data (policy files), validated by deterministic code, versioned per scenario.

### 4.2 Command authorization
- Every tool has a required **risk class**.
- Every agent has an **authorized tool list** and a **risk ceiling**.
- A command is authorized only if: agent owns the tool AND risk ≤ agent ceiling AND policy allows.

### 4.3 Action risk levels
| Risk class | Meaning | Required pipeline |
| --- | --- | --- |
| `READ` | No state change (telemetry, propagation query) | Validation + permission only |
| `STATE_CHANGING` | Changes simulated/spacecraft state | Full gate incl. simulation |
| `HIGH_RISK` | Safety-critical or irreversible | Full gate + mandatory simulation + human approval unless waived in a vetted scenario |

Classification is data-driven per tool ([`DATA_MODEL.md`](DATA_MODEL.md#215-tool)); never a
free-text label an agent chooses.

### 4.4 Agent permissions
`Permissions {tools: [ToolID], read_scopes: [MEMORY_TIER...], write_scopes: [...], risk_ceiling}`.
Enforced at the gate and by the Tool Runtime.

### 4.5 Safety policies
Versioned policy files defining:
- forbidden action patterns (e.g., `execute *` is never granted to any agent),
- required-simulation classes,
- human-approval thresholds,
- safe-mode triggers and entry/exit conditions,
- per-scenario policy revisions (with justification).

### 4.6 Forbidden actions
- Any tool not explicitly granted to an agent (deny-by-default).
- Actions exceeding the agent's risk ceiling.
- Patterns violating policy (e.g., writing audit log, disabling safety, changing permission
  tables, arbitrary code execution). These are **always** rejected with `SAFETY_REJECTED` and
  a typed reason code.

### 4.7 Simulation requirements
- `STATE_CHANGING` and `HIGH_RISK` actions require a successful simulation before approval.
- Simulation must cover the action plus a policy-defined horizon, with worst-case bounds.
- Simulation failure ⇒ action denied (fail closed).

### 4.8 Human approval thresholds
Human approval is required when:
- risk class = `HIGH_RISK`, or
- policy marks the action as human-gated (e.g., mission abort, thruster burns in certain
  phases, override of an active safety lock), or
- the operator has enabled "require human for all state changes" (an operator-selected mode).

Human approvals are recorded with operator identity.

### 4.9 Emergency / safe-mode behavior
- `SAFE_MODE_ENTERED` is deterministic, deterministic-triggered (hard telemetry floors,
  operator command, or safety policy). It aborts in-flight actions, parks attitude, reduces
  load to a safe baseline, and alerts operators.
- Safe-mode exit requires operator confirmation or a validated recovery plan.
- Safe mode never relies on an LLM.

### 4.10 Audit logging
- Append-only, tamper-evident (hash-chained), written by the Event System / audit service
  only. Agents cannot write audit records.
- Content: full gate result, action, proposer, approvals, rejections, timestamps, trace IDs.

---

## 5. Safety checks matrix (per action)

| Check | Who performs | Failure behavior |
| --- | --- | --- |
| Schema validation | Gate (deterministic) | Reject |
| Permission check | Gate (deterministic) | Reject |
| Constraint validation | Gate (deterministic) | Reject |
| Safety policy | Policy engine (deterministic) | Reject |
| Simulation | Simulator (deterministic physics) | Reject if failed/divergent |
| Verification (deterministic) | Verification Layer | Reject |
| Verification (semantic/critic) | Critic agent (LLM) | Reject or needs-revision |
| Human approval | Operator | Hold (no execution) |

---

## 6. Safety vs. verification (distinction)

- **Safety** answers: *is this action permitted under current policy, permissions, and risk?*
- **Verification** answers: *is this action correct, consistent with the plan, and will it
  achieve its stated effect (per simulation)?*
Both must pass. A safe-but-wrong action is caught by verification; a right-but-unsafe action
is caught by safety.

---

## 7. V0.1 safety spec (documented, not implemented)

- Seed policies: low-battery operational floor, safe-mode floor, thermal envelope,
  attitude-rate envelope, no-imaging-below-power-floor.
- Seed risk classes: `get_spacecraft_state` / `propagate_orbit` / `calculate_power` /
  `check_target_visibility` = READ; `point_spacecraft` / `capture_image` = STATE_CHANGING;
  `simulate_action` / `validate_action` = READ (they evaluate, never apply).
- Seed human-approval: none in nominal Phase-1 scenario (research autonomy), but operator
  override always available; HIGH_RISK always human-gated.
- Safe-mode: battery < hard floor ⇒ deterministic safe mode (no LLM in the loop).

---

## 8. Safety invariants checklist (definition of done)

- [ ] Every state-changing path documented to traverse the gate.
- [ ] No bypass paths identified in design or implementation.
- [ ] Simulation requirement enforced for STATE_CHANGING/HIGH_RISK.
- [ ] Audit records cannot be written by agents.
- [ ] Fail-closed behavior specified for safety/sim/verification unavailability.
- [ ] Safe-mode entry/exit deterministic and operator-accessible.
