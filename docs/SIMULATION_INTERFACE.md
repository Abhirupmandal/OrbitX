# ORBIT-X Simulation Interface

Status: **Phase 0 — Interface specification. No simulator is installed or integrated.**

---

## 1. Purpose and boundary

Simulation answers the question the AI system must ask before anything changes state:

> **"What happens if I execute this action?"**

The Simulation Interface is the contract between ORBIT-X's control plane (agents, Meta-Agent,
verifiers) and deterministic physical simulation. Key invariants:

1. **Simulation operates on copies.** A simulation never mutates authoritative spacecraft
   state; it ingests a snapshot and produces a predicted state.
2. **Simulation is never the authoritative state.** Only the Execution Layer mutates the real
   (simulated-real, i.e. "live sim") state.
3. **Deterministic.** Given the same snapshot, actions, faults, and seed, the same output is
   produced. Seeds are always recorded.
4. **Fail closed.** If simulation is unavailable, state-changing actions are denied.
5. **Labeled synthetic.** All simulation outputs carry `synthetic: true` provenance.

The interface is implementation-agnostic. Two **fidelity tiers** implement it, and they must
never be conflated (see [`ARCHITECTURE.md`](ARCHITECTURE.md#9-simulation-strategy--lightweight-simulator-vs-high-fidelity-engines)):

```
ORBIT-X Simulation Interface
    ├── Lightweight deterministic simulator   # Phase 1 — agent/safety/testing development
    ├── Basilisk adapter (future)             # high-fidelity
    └── Orekit adapter (future)               # high-fidelity
```

- The **lightweight deterministic simulator** models simplified spacecraft state transitions.
  It is deterministic development infrastructure. It is **not** a scientifically authoritative
  orbital mechanics engine and **must not be presented as high-fidelity physics**.
- The **Basilisk/Orekit adapters** provide high-fidelity physics when required, behind the
  same contract.

No external library is installed in Phase 0/0.1.

---

## 2. Domain coverage

The interface must eventually expose these simulation capabilities:

| Capability | Produces | Deterministic |
| --- | --- | --- |
| `propagate` | OrbitState at epoch(s) | yes |
| `attitude` | AttitudeState under torques/pointing law | yes |
| `power` | PowerState given loads, eclipse, panels | yes |
| `thermal` | ThermalState given heat loads, radiator | yes |
| `comms` | CommsState given links, buffer, rates | yes |
| `payload` | PayloadState / image availability | yes |
| `sensors` | Measurements/observations given true state | yes (with seed) |
| `actuators` | Effect of actuator commands on state | yes |
| `faults` | Fault effects and propagation | yes (with seed) |
| `action` | State delta from a single action | yes |
| `what_if` | Prediction over action + horizon | yes |

---

## 3. Interface contract (protocol-level)

```
SimulationService
  run_simulation(request: SimulationRequest) -> SimulationResult

SimulationRequest
  simulation_id      ULID
  mission_id         ULID
  scenario_name      str            # versioned scenario/playbook name
  initial_state      SpacecraftStateRef   # immutable snapshot reference
  actions            list[SimulatedAction]   # ordered proposed actions to apply
  faults             list[FaultSpec]         # active faults to model
  horizon_s          float           # simulate this far ahead
  step_s             float           # output step
  physics_profile    str | null      # e.g. "two_body" | "j2" | "full_dynamics"
  seed               int | null      # for stochastic elements (sensors, faults); null = deterministic only
  requirements       SimRequirements # e.g. "must_include_worst_case_bounds"
  config_version     str             # simulator config hash
  trace_span_id      ULID

SimulatedAction
  index        int
  tool_name    str
  arguments    TypedArguments
  apply_at_s   float            # when in the sim timeline to apply
  risk_class   enum[STATE_CHANGING, HIGH_RISK]

SimulationResult
  simulation_id         ULID
  status                enum[COMPLETED, FAILED, DIVERGED, CANCELLED]
  predicted_states      list[SimStatePoint]    # time-ordered (t, state snapshot)
  final_state           SpacecraftStateRef
  outcome_metrics       list[Metric]           # e.g. battery_min, max_temp
  success_criteria      list[SuccessCriterionResult]
  constraint_violations list[ConstraintViolation]  # envelope breaches found
  error                 Error | null
  synthetic             true                   # always
  simulator_version     str
  config_version        str
  seed                  int | null
  wall_time_ms          int                    # for cost measurement (research metric)
```

---

## 4. Separation of simulation from execution

```
┌──────────────────────────┐      ┌──────────────────────────────┐
│ CONTROL PLANE            │      │ TRUSTED PLANE                │
│ Agents / Meta-Agent      │      │ Execution Gate               │
│   propose actions        │      │  ├─ permission/policy        │
│ Critic / Verifier        │      │  ├─ SIMULATION (this doc)    │
│   review proposals       │      │  ├─ verification             │
└──────────────────────────┘      │  └─ apply to live state      │
        │                         └──────────────────────────────┘
        │  what-if (copies)                     │ apply (live)
        ▼                                       ▼
┌───────────────────────────────────────────────────────────────┐
│ SIMULATOR BOUNDARY                                            │
│  clone(state) → run(actions, faults) → predicted state        │
│  NEVER mutates live state                                     │
└───────────────────────────────────────────────────────────────┘
```

Execution applies an approved action to the **live simulated spacecraft** via the actuator
interface (Execution Layer) — this is still simulation of the vehicle, but it is the
authoritative run state, distinct from any `what_if` prediction.

---

## 5. What-if semantics for agents

Agents access simulation **only** through read-only tools, e.g. `simulate_action`. The tool:

1. Clones the current authoritative snapshot.
2. Runs the SimulationRequest.
3. Returns the `SimulationResult` (predicted states, outcome metrics, constraint violations).

The result is data: agents reason over it, they do not trust it blindly. The Verifier uses the
same interface for the official pre-execution simulation; the Critic reviews whether the chosen
plan is consistent with simulation evidence.

---

## 6. Determinism and reproducibility

- Same `(initial_state, actions, faults, physics_profile, seed, config_version)` ⇒ same result.
- Seeds recorded per run; scenario definitions versioned in `scenarios/` (Phase 1+).
- Wall-clock timing (`wall_time_ms`) is intentionally **not** part of determinism — it is a
  research cost metric, collected but excluded from outcome comparisons.
- Floating-point: fixed policy per physics profile (e.g., documented tolerances) so two
  machines produce bit-comparable results where the research demands it; otherwise tolerance-based
  comparison (defined in [`TESTING_STRATEGY.md`](TESTING_STRATEGY.md)).

---

## 7. Candidate backends (evaluation only, no install)

| Backend | Language | License | Strengths | Concerns |
| --- | --- | --- | --- | --- |
| Basilisk | C++/Python | ISC | Full astrodynamics + sim framework, active community | Build weight; learning curve; Windows build effort |
| Orekit | Java | Apache-2.0 | High-precision propagation, standards-compliant | JVM dependency; integration bridge (Py4J/pyoorekit) complexity |
| poliastro | Python | MIT | Lightweight, easy vertical slice | Less fidelity than full dynamics |
| astropy+sgp4 | Python | BSD | Fast TLE/two-body for early tests | Not a full simulator |

Early vertical slices will likely use a lightweight Python profile; Basilisk/Orekit adapters
plug into the same interface later. Full trade study is in
[`TECHNOLOGY_DECISIONS.md`](TECHNOLOGY_DECISIONS.md#simulation-engines-basilisk-orekit-poliastro).

---

## 8. Fault modeling in simulation

Faults are injected or emergent within a scenario:

```
FaultSpec
  fault_id       ULID
  fault_type     enum[BATTERY, THERMAL, ATTITUDE, COMMS, PAYLOAD, ORBIT, OTHER]
  onset_s        float           # sim-relative onset time
  severity       enum[LOW, MEDIUM, HIGH, CRITICAL]
  parameters     TypedArguments  # e.g. capacity_derate, temp_offset, comms_dropout
  injected       true            # fault-injection experiments are synthetic and labeled
```

Simulation must model fault effects deterministically and surface `constraint_violations`
produced during the what-if window — this is how recovery plans are validated before execution.

---

## 9. Acceptance criteria for the simulation boundary (Phase 0 gate)

- [ ] Interface contract defined above is stable and complete for V0.1 capabilities.
- [ ] Simulation cannot mutate authoritative state (invariant documented).
- [ ] Synthetic provenance requirement is explicit.
- [ ] Determinism and seed policy documented.
- [ ] Fault simulation surface defined.
- [ ] Fidelity tiering is explicit: the lightweight simulator is documented as
      non-authoritative development infrastructure, distinct from Basilisk/Orekit adapters.
- [ ] Backend evaluation deferred to implementation phases with a decision record.
