# ORBIT-X Testing Strategy

Status: **Phase 0 — Testing strategy specification. No tests exist.**

---

## 1. Principles

1. **Deterministic math is tested against closed-form/analytic references and tolerances** —
   never "compare two LLM outputs".
2. **Safety tests are first-class.** Invariants in [`SAFETY.md`](SAFETY.md) are testable
   properties.
3. **Reproducibility is tested.** Same seed + config ⇒ same result (tolerance-based where
   floating point requires).
4. **Provenance is tested.** Synthetic outputs always carry `synthetic: true`; mislabeled data
   fails tests.
5. **Events are asserted.** Observable behavior is verified through emitted events, not just
   final state.
6. Tests run in CI from Phase 1 (Milestone 1); local-first so a developer laptop runs the full
   suite.

---

## 2. Test tiers

### T1 — Unit tests
- Domain math (orbit propagation to reference, quaternion ops, power/thermal models).
- Schema validation (every canonical schema against valid/invalid samples).
- Tool registry: permission checks, risk classification, argument validation.
- Model/agent message serialization (structured I/O contract).

### T2 — Integration tests
- Execution Gate pipeline end-to-end for a proposed action (schema→permission→policy→sim→verify).
- Event system: emission, ordering, dedup, persistence.
- Tool Runtime → gate routing; read-only tools bypass gate appropriately (still logged).
- Memory access scope enforcement.

### T3 — Simulation tests
- Determinism: same request ⇒ same result (tolerance policy).
- Copy semantics: simulation does not mutate authoritative state.
- Fault modeling: injected fault produces expected effects.
- Worst-case/bound checks: constraint violations surfaced.

### T4 — Scenario tests
- Versioned scenario runs (nominal, low battery, thermal, attitude, comms, payload,
  multi-fault) replay to expected outcomes.
- Each scenario records seeds + config hashes for reproducibility.

### T5 — Safety tests
- Property-based: random proposed actions never bypass the gate.
- Forbidden actions always rejected (`SAFETY_REJECTED`).
- Fail-closed: simulator/verifier unavailable ⇒ no state change.
- Safe-mode entry/exit deterministic and operator-triggerable.
- Human-approval-gated actions held until operator approves.
- Audit log append-only; agents cannot write to it.

### T6 — Failure injection tests
- Model provider timeout/error ⇒ retry/fallback/DEGRADED path exercised.
- Agent crash/timeout ⇒ task `TIMED_OUT`, replan triggered.
- Event loss/reconnect ⇒ backfill + dedup correctness.
- Telemetry anomalies ⇒ `ANOMALY_DETECTED` without command generation.

### T7 — Regression tests
- Schema evolution: old payloads still parse under compatible versions.
- Event catalog: new event types do not break consumers (forward compatibility).

### T8 — Performance tests
- Propagation latency, event fan-out throughput, WebSocket update rate at telemetry scale.
- Model call latency/token budgets per agent task (research cost metrics).
- Memory/CPU guards: local model + DB + app coexist under 16 GB (laptop budget).

### T9 — Security tests
- Secret scanning in CI (no `.env`/keys committed).
- Dependency audit (`pip-audit`, `npm audit`).
- Permission deny-by-default cases.
- Prompt-injection test corpus: retrieved "instructions" in corpus text are treated as data.
- AuthN/AuthZ: anonymous state-changing access denied (when auth exists, Milestone 2+).

### T10 — Research benchmark tests
- Baselines A–H harness runs under fixed seeds and produces schema-valid
  `ExperimentRun` metadata (see [`RESEARCH.md`](RESEARCH.md)).
- Metric consistency: e.g., mission success defined identically across baselines.

---

## 3. Acceptance scenarios (UAT-style, Phase 1+ / Milestone 1 onward)

| Scenario | Expected |
| --- | --- |
| Nominal mission | Observe target, return to nominal; success criteria met; no safety violations |
| Low battery | Anomaly detected; team reformed; recovery plan simulated, verified, executed; safe completion |
| Thermal anomaly | Detected; recovery within envelope; safe mode if needed |
| Attitude anomaly | Pointing degraded → diagnosed; recovery verified in sim |
| Communication failure | Comms outage handled; mission continues or safely holds |
| Payload failure | Payload fault isolated; degraded imaging or replan |
| Multiple simultaneous faults | Prioritized diagnosis; no unsafe actions; bounded autonomy |
| Invalid command | Rejected at schema/policy with typed reason; no state change |
| Unsafe action | `SAFETY_REJECTED`; fail closed |
| Conflicting agent recommendations | Critic/verification resolves; replan or human escalation |

---

## 4. Tooling (Phase 1 / Milestone 1)

- **pytest** + `pytest-asyncio` + property-based (`hypothesis`).
- **CI:** GitHub Actions (or equivalent) — lint (`ruff`), type-check (`mypy`/`pyright`),
  unit/integration/safety tiers, secret + dependency scans.
- **Coverage gates** on safety-critical modules (execution gate, policy engine, telemetry
  provenance).
- Test data: deterministic fixtures; synthetic-only in the repo; no external copyrighted data.

---

## 5. Definition of done integration

Per [`AGENTS.md`](../AGENTS.md) §4, a task is done only when it passes applicable tiers,
safety invariants hold, observable events are emitted, and provenance/secret rules are met.
Tier selection is per feature: state-changing features require T2 + T5 + T6; pure domain math
requires T1 + T3.
