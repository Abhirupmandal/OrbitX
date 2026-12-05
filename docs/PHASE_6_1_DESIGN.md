# ORBIT-X Phase 6.1 — Model Routing Integration & Resource Enforcement Design

**Status:** DESIGN & IMPLEMENTATION  
**Branch:** `feature/phase-6-1-routing-enforcement`  
**Base Audit:** `docs/PHASE_6_FINAL_AUDIT.md`

---

## 1. Objective

Close the two gaps identified in the Phase 6 Final Audit without expanding into Phase 7:
1. Integrate `MetaAgent.assign_models(...)` into `MultiAgentOrchestrator.run(...)` and persist resulting `ModelInferenceTrace` rows.
2. Enforce all `HardwareBudget` fields (`max_model_calls`, `max_inference_time_s`, `max_tokens`, `max_concurrent_requests`, `max_context_size`, `max_vram_mb`, `max_ram_mb`) at runtime via a thread-safe `HardwareBudgetEnforcer`.

---

## 2. Budget Scopes & Reservation Lifecycle

| Limit | Scope | Enforcement Mechanism |
| --- | --- | --- |
| `max_model_calls` | Per orchestration run | Atomic counter checked & incremented on reservation |
| `max_tokens` | Per orchestration run | Estimated tokens reserved pre-call, reconciled with provider usage post-call |
| `max_concurrent_requests` | Per orchestration run | Active slot counter guarded by `threading.Lock` and released in `finally` |
| `max_inference_time_s` | Per inference call | Wall-clock deadline checked around inference dispatch |
| `max_context_size` | Per inference call | Checked in `AdaptiveModelRouter.route()` |
| `max_vram_mb` / `max_ram_mb` | Per inference call | Checked in `AdaptiveModelRouter.route()` (`ESTIMATED` unless measured) |

- Missing/unknown memory measurements are never treated as unlimited (`memory_source = "UNAVAILABLE"` or `"ESTIMATED"`).
- Exhaustion routes safely to `orbitx-deterministic-baseline` or a structured refusal — never bypassed via retries.

---

## 3. Acceptance Criteria

1. `MultiAgentOrchestrator.run(...)` calls `MetaAgent.assign_models(...)` only for selected agents, preserves permissions/`risk_ceiling="READ"`, and records `model_assignments` + `model_traces` on `OrchestrationRunTrace`.
2. `HardwareBudgetEnforcer` enforces `max_model_calls`, `max_tokens`, `max_concurrent_requests`, and `max_inference_time_s` with guaranteed concurrency release in `finally`.
3. `/orchestration/run` persists `ModelInferenceTraceRow` rows to SQLAlchemy DB.
4. All 13 failure modes, concurrency tests, and existing 414+ regression tests pass.
