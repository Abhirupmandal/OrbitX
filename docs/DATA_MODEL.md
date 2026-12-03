# ORBIT-X Data Model

Status: **Phase 0 — Canonical schema specification. No implementation.**

This document defines the canonical, typed schemas for ORBIT-X domain objects. They are the
single source of truth for data shapes. Phase 0 does **not** install Pydantic or write code;
these contracts are specified here so that implementation later has a deterministic target.

---

## 1. Global conventions

- **IDs:** ULIDs unless a doc explicitly says otherwise.
- **Timestamps:** ISO-8601 UTC strings, always with timezone (`Z`).
- **Units:** SI. Angles in radians unless labeled. Attitude quaternions are the canonical
  representation; convention is Hamiltonian (NASA standard: `q = [q0, q1, q2, q3]`,
  scalar-first). Euler angles are never a primary exchange format.
- **Frames:** Earth-Centered Inertial (ECI, J2000) for absolute states; Body frame for
  attitude; a documented target frame for observation geometry. All frame names are explicit
  strings in the schemas below.
- **Typed schemas, not dicts.** Every domain object has a name, version, and field types.
  Arbitrary dictionaries are prohibited as the primary domain model.
- **Schema versioning:** every schema carries `schema_version`. Future migrations bump
  versions; consumers negotiate versions explicitly.
- **JSON Schema (draft 2020-12)** is the interchange form; Python/Pydantic and TypeScript
  types are derived from it.

---

## 2. Canonical schemas (specification form)

Field lists below are the normative minimum. Optional fields are marked `?`.

### 2.1 Spacecraft

```
Spacecraft
  spacecraft_id   ULID
  name            str
  version         str                 # vehicle configuration version
  mass_kg         float
  dry_mass_kg     float               ?
  structure       VehicleStructure    # body axes, principal inertia, sun/body geometry
  subsystems      list[SubsystemRef]  # authoritative subsystem inventory
  schema_version  int
```

### 2.2 Subsystem

```
Subsystem
  subsystem_id    ULID
  spacecraft_id   ULID
  subsystem_type  enum[ORBIT, ATTITUDE, POWER, THERMAL, COMMS, PAYLOAD, STRUCTURE, OTHER]
  name            str
  nominal_operating_envelope  Envelope  # limits (voltage, temp, current, ...)
  schema_version  int
```

### 2.3 Telemetry

```
Telemetry
  telemetry_id     ULID
  spacecraft_id    ULID
  timestamp        ISO-8601 UTC
  source           enum[SIMULATED, REAL]      # provenance — REQUIRED, never omitted
  source_version   str                        # simulator/version or instrument id
  orbit            OrbitState
  attitude         AttitudeState
  power            PowerState
  thermal          ThermalState
  comms            CommsState
  payload          PayloadState
  warnings         list[Warning]              ?
  schema_version   int
```

### 2.4 OrbitState

```
OrbitState
  frame            str                 # "ECI_J2000"
  epoch            ISO-8601 UTC
  r_m              [float,float,float] # position, meters
  v_m_s            [float,float,float] # velocity, m/s
  elements         OrbitalElements ?   # derived, for display/tools
```

### 2.5 AttitudeState

```
AttitudeState
  frame            str                         # "ECI_J2000_TO_BODY"
  q                [float,float,float,float]   # scalar-first Hamiltonian quaternion
  omega_rad_s      [float,float,float]         # body angular rates
  pointing_target  TargetRef ?                 # nominal pointing target
```

### 2.6 PowerState

```
PowerState
  battery_soc        float                # 0..1 state of charge
  battery_voltage_V  float
  battery_current_A  float
  load_power_W       float
  solar_power_W      float                # generated
  solar_panel_status enum[NOMINAL, DEGRADED, OFF]
  charge_power_W     float ?
```

### 2.7 ThermalState

```
ThermalState
  bus_temperature_K      float
  radiator_temperature_K float ?
  heater_power_W         float ?
  status                 enum[NOMINAL, WARNING, CRITICAL]
```

### 2.8 CommsState

```
CommsState
  uplink_status    enum[UP, DOWN, DEGRADED]
  downlink_status  enum[UP, DOWN, DEGRADED]
  data_rate_bps    float ?
  buffer_bytes     int    ?
```

### 2.9 PayloadState

```
PayloadState
  payload_id     ULID
  mode           enum[STANDBY, READY, IMAGING, FAULT, OFF]
  last_image_ref ImageRef ?
  temperature_K  float ?
  status         enum[NOMINAL, WARNING, CRITICAL]
```

### 2.10 Mission

```
Mission
  mission_id      ULID
  mission_type    enum[OBSERVE_TARGET, CONSTELLATION_COORD, FAULT_RECOVERY, OTHER]
  goal            MissionGoal              # typed goal object
  initial_state   SpacecraftStateRef
  scenarios       list[ScenarioRef]        ?
  status          enum[CREATED, ACTIVE, COMPLETED, FAILED, ABORTED, PAUSED]
  created_at      ISO-8601 UTC
  started_at      ISO-8601 UTC ?
  completed_at    ISO-8601 UTC ?
  schema_version  int
```

### 2.11 MissionGoal

```
MissionGoal
  goal_id        ULID
  mission_id     ULID
  description    str
  targets        list[TargetRef]
  success_criteria  list[SuccessCriterion]   # measurable, checkable by Verifier
  constraints    Constraints                 # time, energy, comms budgets
  priority       enum[LOW, NORMAL, HIGH, CRITICAL]
```

### 2.12 MissionState

```
MissionState
  mission_id      ULID
  phase           enum[INIT, ANALYSIS, PLANNING, EXECUTION, RECOVERY, SAFE_HOLD, COMPLETED, FAILED]
  roster          AgentRosterRef
  plan            PlanRef ?
  current_action  ActionRef ?
  state_epoch     ISO-8601 UTC
  status          enum[ACTIVE, PAUSED, COMPLETED, FAILED, ABORTED]
  summary         str ?
```

### 2.13 Agent (registry card)

Defined fully in [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md#2-agent-identity-agentcard).
Data form:

```
Agent
  agent_id       ULID
  name           str
  role           str
  description    str
  capabilities   list[CapabilityID]
  allowed_tools  list[ToolID]
  permissions    Permissions
  constraints    Constraints
  memory_access  MemoryAccess
  model_config   ModelConfig
  confidence     float ?      # last reported
  status         enum[INACTIVE, ACTIVE, BUSY, ERROR, DRAINING]
  health         enum[HEALTHY, DEGRADED, UNHEALTHY]
  metadata       dict
  schema_version int
```

### 2.14 AgentTask / AgentResult

Full contract in [`AGENT_CONTRACT.md`](AGENT_CONTRACT.md#5-task-and-result-contract).
Data forms:

```
AgentTask
  task_id      ULID
  mission_id   ULID
  agent_id     AgentID
  kind         enum[TASK, ANALYSIS, PROPOSAL, CRITIQUE, RECOVERY_PLAN]
  goal         str
  context      ContextRef[]
  constraints  Constraints
  requires     CapabilityID[]
  created_at   ISO-8601 UTC

AgentResult
  result_id     ULID
  task_id       ULID
  agent_id      AgentID
  status        enum[SUCCEEDED, FAILED, PARTIAL, ABORTED, TIMED_OUT, CANCELLED]
  outputs       list[TypedOutput]
  proposed_actions list[ProposedAction] | []
  confidence    float ?
  summary       str ?
  error         Error ?
  usage         Usage        # model calls, tokens, latency
  trace_span_id ULID
  completed_at  ISO-8601 UTC
```

### 2.15 Tool

Full contract in [`ARCHITECTURE.md`](ARCHITECTURE.md#35-tool-runtime) and
[`SAFETY.md`](SAFETY.md#tool-risk-classification).

```
Tool
  tool_id              ULID
  name                 str           # e.g. "propagate_orbit"
  description          str
  input_schema         JSONSchema
  output_schema        JSONSchema
  permissions          Permissions
  side_effects         enum[NONE, STATE_CHANGE, EXECUTION]
  risk_class           enum[READ, STATE_CHANGING, HIGH_RISK]
  timeout_ms           int
  deterministic        bool          # true for pure deterministic tools
  simulation_available bool          # can this tool run in a simulation context?
  schema_version       int
```

### 2.16 ToolCall

```
ToolCall
  call_id         ULID
  tool_id         ToolID
  agent_id        AgentID | null     # null for deterministic system calls
  arguments       TypedArguments     # validated against input_schema
  result          TypedOutput ?
  status          enum[PENDING, VALIDATED, REJECTED, RUNNING, SUCCEEDED, FAILED, TIMED_OUT, CANCELLED]
  risk_class      enum[READ, STATE_CHANGING, HIGH_RISK]
  execution_gate  GateResultRef ?    # if state-changing, the gate record
  trace_span_id   ULID
  started_at      ISO-8601 UTC ?
  completed_at    ISO-8601 UTC ?
```

### 2.17 ProposedAction

```
ProposedAction
  action_id      ULID
  mission_id     ULID
  proposing_agent AgentID
  tool_name      str                  # resolved to a Tool
  arguments      TypedArguments
  intent         str                  # human-readable why (for audit + model)
  risk_class     enum[READ, STATE_CHANGING, HIGH_RISK]
  requires_human_approval bool
  deadline       ISO-8601 UTC ?
  trace_span_id  ULID
```

`ProposedAction` is the **only** vehicle for an agent to request a state change. It enters the
Execution Gate pipeline ([`SAFETY.md`](SAFETY.md)).

### 2.18 Action (executed record)

```
Action
  action_id       ULID
  proposed_action ProposedAction
  gate            GateResult            # full gate record (validation, permission, policy,
                                        # simulation, verification, human approval)
  executed_at     ISO-8601 UTC ?
  result          TypedOutput ?
  status          enum[APPROVED, REJECTED, EXECUTED, FAILED, TIMED_OUT, SUPERSEDED]
  observed_state_after  StateRef ?
  audit_ref       AuditRef
```

### 2.19 Simulation

```
Simulation
  simulation_id      ULID
  scenario_name      str ?          # e.g. "low_battery_recovery_v1"
  initial_state      SpacecraftStateRef
  steps              list[SimStep]  # time-ordered simulated trajectory
  actions_applied    list[ActionRef]
  faults_active      list[FaultRef]
  random_seed        int            # always recorded; 0 if none
  simulator_version  str
  config_version     str
  predicted_final_state StateRef
  status             enum[PENDING, RUNNING, COMPLETED, FAILED, CANCELLED]
  synthetic          true           # ALWAYS true for simulations — must be labeled
  schema_version     int
```

### 2.20 Fault

```
Fault
  fault_id       ULID
  mission_id     ULID
  fault_type     enum[BATTERY, THERMAL, ATTITUDE, COMMS, PAYLOAD, ORBIT, OTHER]
  severity       enum[LOW, MEDIUM, HIGH, CRITICAL]
  injected       bool              # false = emergent/real in sim, true = scenario fault injection
  scenario_ref   ScenarioRef ?
  description    str
  detected_at    ISO-8601 UTC
  resolved_at    ISO-8601 UTC ?
  related_events list[EventRef] ?
```

### 2.21 Diagnosis

```
Diagnosis
  diagnosis_id    ULID
  fault_id        FaultID ?
  mission_id      ULID
  agent_id        AgentID          # diagnosing agent
  hypothesis      str              # structured hypothesis text
  evidence        list[EvidenceRef] # telemetry refs, events, sim results
  confidence      float ?
  status          enum[CANDIDATE, CONFIRMED, REJECTED, SUPERSEDED]
  created_at      ISO-8601 UTC
```

### 2.22 RecoveryPlan

```
RecoveryPlan
  recovery_plan_id ULID
  mission_id       ULID
  diagnosis_id     DiagnosisID ?
  actions          list[PlannedActionRef]  # ordered proposed actions
  safety_checks    list[SafetyCheckRef]
  success_criteria list[SuccessCriterion]
  status           enum[DRAFT, VALIDATED, APPROVED, IN_EXECUTION, COMPLETED, ABANDONED]
  creator_agent_id AgentID
  confidence       float ?
  schema_version   int
```

### 2.23 SafetyCheck

```
SafetyCheck
  check_id       ULID
  action_id      ActionID
  kind           enum[SCHEMA, PERMISSION, CONSTRAINT, POLICY, SIMULATION, VERIFICATION, HUMAN]
  status         enum[PASS, FAIL, WAIVED, REQUIRED, NOT_REQUIRED]
  detail         TypedOutput ?
  checked_by     enum[SYSTEM, HUMAN, CRITIC_AGENT]
  checked_at     ISO-8601 UTC
```

### 2.24 Event

```
Event
  event_id     ULID
  trace_id     ULID
  type         EventType            # see EVENT_MODEL.md
  mission_id   ULID ?
  source       EventSource          # subsystem + component that emitted it
  payload      TypedObject          # schema per event type
  severity     enum[INFO, WARNING, ERROR, CRITICAL]
  timestamp    ISO-8601 UTC
  schema_version int
```

### 2.25 Experiment

```
Experiment
  experiment_id   ULID
  name            str
  baseline        enum[A,B,C,D,E,F,G,H]   # see RESEARCH.md
  scenario_refs   list[ScenarioRef]
  run_config      RunConfig               # seeds, model versions, config hashes
  hardware        HardwareInfo
  environment     EnvInfo                 # software versions, OS
  created_at      ISO-8601 UTC
```

### 2.26 Metric

```
Metric
  metric_id    ULID
  experiment_id ULID ?
  mission_id   ULID ?
  name         str        # e.g. "mission_success", "latency_ms"
  value        float
  unit         str ?
  qualifiers   dict ?     # dimensions: agent count, model, scenario, ...
  recorded_at  ISO-8601 UTC
```

### 2.27 Error (structured)

```
Error
  code        str          # stable machine code, e.g. "MODEL_TIMEOUT"
  message     str
  context     dict ?
  retryable   bool
  cause       Error ?      # nested, for traceability
```

---

## 3. Envelope and versioning strategy

- **Envelope:** `{ "schema": "orbitx.data_model", "version": 1, "object": <schema> }` for
  wire payloads, enabling future negotiation.
- **Backward compatibility:** additive-only within a major version. Breaking changes bump
  `schema_version`; consumers must declare supported versions.
- **Registry:** a future `contracts/` directory will hold JSON Schema files generated from the
  canonical definitions above. Phase 0 creates no such directory.

---

## 4. Derivation plan (implementation phase)

- Pydantic v2 models in `backend/` derived from these definitions.
- TypeScript types in `frontend/` from the same JSON Schema.
- One source of truth (these docs → JSON Schema artifacts) to prevent drift.
