# ORBIT-X — Phase 6.1 Final Verification Audit

**Audited Commit:** `ae99588`  
**Branch:** `feature/phase-6-1-routing-enforcement`  
**Audit Mode:** READ-ONLY (no source, test, migration, or config changes made)  
**Final Verdict:** **CONDITIONAL PASS**

---

## 1. Executive Verdict

**CONDITIONAL PASS** (Updated in Phase 6.1.1 — see [PHASE_6_1_1.md](PHASE_6_1_1.md)) — Phase 6.1 successfully integrates `MetaAgent.assign_models(...)` into `MultiAgentOrchestrator.run(...)`, persists `ModelInferenceTraceRow` records from `POST /orchestration/run`, and adds thread-safe per-run `HardwareBudgetEnforcer` reservation/release accounting without breaking any Phase 1–5 safety invariants. Phase 6.1.1 additionally resolves the non-blocking orchestrator shutdown (`pool.shutdown(wait=False, cancel_futures=True)`), adds `BoundedInferenceExecutor` with `spawn` process isolation (`terminate`/`kill` on timeout), guarantees exactly-once `HardwareBudgetEnforcer.release(...)` idempotency, and records `termination_outcome` + `execution_boundary` on `ModelInferenceTrace`.

Remaining non-critical limitations:
1. `HardwareBudgetEnforcer` is scoped **per orchestration run** (independent concurrent runs have independent budgets, not a system-wide global cap).
2. `SpecialistRunner.run_task(...)` executes deterministic Python tools (`AiToolBroker`); no live local LLM runtime (Ollama/llama.cpp/CUDA PyTorch) is active on the verification host.

---

## 2. Actual Orchestration Integration Evidence

Traced execution path in `backend/app/ai/formation/orchestrator.py`:
1. **Team formation:** `MultiAgentOrchestrator.run(...)` (lines 77–108) calls `self._meta.analyze_requirements(...)` and `self._meta.form_team(...)`.
2. **Task decomposition:** `self._meta.decompose_tasks(...)` (line 123) builds `TaskDefinition` DAG nodes and validates `TaskDependencyGraph` (line 125).
3. **Model assignment (`enable_model_routing=True`):** Lines 149–157 invoke `self._meta.assign_models(plan=plan, requirement=requirement, model_registry=active_model_registry, strategy=routing_strategy, hardware_budget=hw_budget)`.
   - In `backend/app/ai/formation/meta_agent.py` (lines 200–228), `assign_models` iterates strictly over `plan.selected_agents`, calling `AdaptiveModelRouter.route(...)` for each selected agent.
   - If `assign_models(...)` raises an exception, `orchestrator.py` (lines 158–171) catches it, records `assignment_fallback_reason`, and assigns `orbitx-deterministic-baseline` (`deterministic_fallback`) to every selected agent.
   - When `enable_model_routing=False`, `model_assignments` remains `{}` and `model_traces` remains `[]` (verified in `test_orchestrator_integrates_model_assignment_and_preserves_permissions`).
4. **Budget reservation & specialist execution:** Lines 261–385 reserve via `HardwareBudgetEnforcer.try_reserve(...)`, execute `SpecialistRunner.run_task(...)`, release in `finally:` via `enforcer.release(...)`, and append `ModelInferenceTrace` records.
5. **Trace persistence:** In `backend/app/api/routers/orchestration.py` (lines 146–160), `POST /orchestration/run` persists every entry of `trace.model_traces` into `orm.ModelInferenceTraceRow` inside the DB session.
6. **Permission & safety preservation:**
   - `ControlledAgentRegistry` definitions remain immutable (`risk_ceiling == "READ"` verified in `test_phase6_1_integration.py:94-97`).
   - `MultiAgentOrchestrator.run(...)` returns an inert `DecisionProposal` with `requires_human_approval == True` (`test_phase6_1_integration.py:90`) and never mutates `SpacecraftState` (`st.attitude.pointing_target == "nadir"`, line 91).

---

## 3. Deadline Enforcement Findings

Inspected `backend/app/ai/formation/orchestrator.py` lines 266–327:
- **Mechanism:** `effective_timeout = min(t.timeout_s, hw_budget.max_inference_time_s)` (lines 289–293) is passed to `futures[t.task_id].result(timeout=effective_timeout)` (line 299).
- **Is a provider call interrupted or cancelled after the deadline?** **No.** Python `concurrent.futures.Future.result(timeout=...)` only raises `FuturesTimeoutError` in the calling thread; it cannot preempt or kill an already-running thread in `ThreadPoolExecutor`.
- **Is timeout enforced around a real provider invocation?** **No.** `SpecialistRunner.run_task(...)` (`backend/app/ai/formation/specialists.py`) executes deterministic `AiToolBroker` tool calls and does not invoke `OllamaModelAdapter`, `LlamaCppModelAdapter`, or `MockModelProvider`.
- **Can a timed-out call continue running in a background thread?** **Yes.** Furthermore, because `with ThreadPoolExecutor(...) as pool:` (`orchestrator.py:266`) calls `pool.shutdown(wait=True)` on context exit, the batch will wait for any timed-out worker thread to finish before proceeding.
- **Is concurrency reservation released correctly?** **Yes** at the `HardwareBudgetEnforcer` counter level — `enforcer.release(resv, actual_tokens=0)` is inside `finally:` (`orchestrator.py:324–327`).
- **Can retries bypass the deadline?** **No** — there is no retry loop inside `MultiAgentOrchestrator.run(...)`.
- **What happens if a provider ignores cancellation?** The worker thread continues until completion (blocking `ThreadPoolExecutor.__exit__`), while `records_by_id[t.task_id]` is marked `TaskStatus.TIMED_OUT` and the `ModelInferenceTrace` records `status="TIMEOUT"`.

---

## 4. Concurrent Budget Accounting Findings

Inspected `backend/app/ai/routing/budget.py` (lines 23–105) and `backend/app/ai/formation/orchestrator.py` (lines 144–146, 261–385):
- **Exact Scope:**
  - `max_model_calls`, `max_tokens`, `max_concurrent_requests`: **Per orchestration run** (`HardwareBudgetEnforcer(hw_budget)` is instantiated inside `MultiAgentOrchestrator.run(...)` at line 145). **Not shared across separate concurrent orchestration runs.**
  - `max_inference_time_s`, `max_context_size`, `max_vram_mb`, `max_ram_mb`: **Per task / per routing request**.
- **Atomicity:** `try_reserve`, `release`, and `snapshot` acquire `self._lock` (`threading.Lock`), so concurrent threads within one orchestration run cannot race past `max_model_calls`, `max_concurrent_requests`, or `max_tokens`.
- **Release & Exception Behavior:**
  - `enforcer.release(resv, actual_tokens=...)` runs in `finally:`, decrementing `_active_concurrent` even when `FuturesTimeoutError` or an unexpected exception occurs.
  - On exception/timeout (`out is None`), `actual_tok = 0` is passed to `release`, which reconciles `_tokens_used` down by `reserved_tokens` while keeping `_model_calls_used` incremented by `1`.
- **Exhaustion Behavior:** Denied reservations return `BudgetReservation(..., granted=False, exhaustion_reason=...)`, record `budget_exhaustion_reason`, force `fallback_used=True` with `orbitx-deterministic-baseline`, and emit `status="FALLBACK"` on `ModelInferenceTrace`.
- **Cross-run Guarantee Limitation:** Because no global/process-wide `HardwareBudgetEnforcer` exists, two simultaneous `POST /orchestration/run` calls each receive their own `HardwareBudget` envelope and can exceed a single global limit if aggregate host capacity is constrained.

---

## 5. Resource Measurement Findings

| Metric | Actual Source | Classification | Enforced or Informational |
| --- | --- | --- | --- |
| `estimated_vram_mb` / `estimated_ram_mb` | Static `ModelDefinition` catalog values in `ModelRegistry` (`registry.py`) | **Estimated** | Enforced at routing time (`AdaptiveModelRouter.route`, `router.py:52–61`) |
| `measured_memory_mb` | Hardcoded `None` in `orchestrator.py:361` | **Unavailable** | Informational (`memory_source="ESTIMATED"` if `ModelDefinition` exists else `"UNAVAILABLE"`) |
| `input_tokens` / `output_tokens` | `SpecialistOutput.tokens_used` (deterministic estimate) / `0` (`orchestrator.py:357–359`) | **Estimated** (`token_source="ESTIMATED"`) | Enforced via `HardwareBudgetEnforcer.try_reserve` / `release` |
| `latency_ms` | `time.perf_counter()` around `Future.result(...)` (`orchestrator.py:294, 360`) | **Measured** (wall-clock task execution) | Enforced via `effective_timeout` (non-preemptive) |
| `context_size` | `min(2048, hw_budget.max_context_size)` (`orchestrator.py:356`) | **Configured / Bounded** | Enforced in `AdaptiveModelRouter.route` (`router.py:42–44`) |

- **Unavailable Memory Safety:** `ModelDefinition.estimated_vram_mb` and `estimated_ram_mb` are required non-negative integers (`Field(ge=0)`), and `AdaptiveModelRouter.route` rejects any model whose `estimated_vram_mb > max_vram_mb` or `estimated_ram_mb > max_ram_mb` (unless `allow_cpu_fallback=True`, `fits_ram`, and `estimated_vram_mb == 0`). Unavailable live GPU probes (`measured_memory_mb=None`) never unlock larger models.

---

## 6. Evaluation Interpretation (`Phase6Evaluator.evaluate_orchestration_integration`)

Reproduced directly on `ae99588` (`trials=10`):

| Mode | `success_rate` | `model_traces_per_run` | `fallback_frequency` | `tokens_per_run` | `mean_latency_ms` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `A_DETERMINISTIC_ONLY` | 1.0 | 0.0 | 0.0 | 1700.0 | 6.182 |
| `B_ROUTING_DET_FALLBACK` | 1.0 | 3.0 | 1.0 | 1700.0 | 8.098 |
| `C_ROUTING_MOCK_PROVIDER` | 1.0 | 3.0 | 0.667 | 1700.0 | 8.879 |

- **Why `A_DETERMINISTIC_ONLY` reports `tokens_per_run = 1700` with `0.0` model traces:** `experiments.py:271` accumulates `tr.team_result.resource_usage.tokens_used`, which sums `SpecialistOutput.tokens_used` (deterministic `AgentDefinition.estimated_token_budget` for `agent.orbit_analysis`, `agent.power_analysis`, and `agent.mission_reasoning`), not `ModelInferenceTrace` tokens.
- **Why `B_ROUTING_DET_FALLBACK` has `fallback_frequency = 1.0`:** All 3 selected agents are routed under `RoutingStrategy.DETERMINISTIC_FALLBACK`, yielding `used_deterministic_fallback=True` on all 3 traces (`3/3 = 1.0`).
- **Why `C_ROUTING_MOCK_PROVIDER` has `fallback_frequency = 0.667`:** Verified directly on `ae99588`:
  - `ModelRegistry` marks only `orbitx-deterministic-baseline` and `mock-ci-reasoner` as `READY` (all Ollama/llama.cpp entries are `UNAVAILABLE`).
  - `mock-ci-reasoner` only supports `["mission_synthesis", "fault_diagnosis", "telemetry_check"]`.
  - Consequently, `agent.orbit_analysis` (`orbit_check`) and `agent.power_analysis` (`power_check`) fall back to `orbitx-deterministic-baseline` (`fallback_used=True`), while `agent.mission_reasoning` (`mission_synthesis`) selects `mock-ci-reasoner` (`fallback_used=False`) — `2/3 = 0.667`.
  - **Crucial distinction:** In the remaining 1/3 (`mock-ci-reasoner`), `SpecialistRunner.run_task(...)` still executed deterministic Python tools (`AiToolBroker`) and did **not** invoke `MockModelProvider.infer(...)`. Thus, validated specialist outputs and evidence grounding come from deterministic Python tools, not mock LLM generation.
- **What `success_rate` actually measures:** `experiments.py:272` checks `tr.team_result.status == "COMPLETED"` — i.e., **orchestration DAG completion** without failed/exhausted tasks. It does **not** measure real model reasoning quality, and **no improvement in model intelligence or mission performance is claimed**.

---

## 7. Test Coverage and Missing Tests

Inspected `backend/tests/test_phase6_1_integration.py` (5 tests) and `backend/tests/test_phase6_models.py` (6 tests):

| Scenario | Covered? | Location / Notes |
| --- | --- | --- |
| Model-call exhaustion | Yes | `test_hardware_budget_enforcer_limits_and_release`, `test_orchestrator_budget_exhaustion_and_assignment_failure_fallback` |
| Token exhaustion | Yes | `test_hardware_budget_enforcer_limits_and_release` |
| Concurrency exhaustion | Yes | `test_hardware_budget_enforcer_limits_and_release` |
| Context overflow & VRAM exhaustion | Yes | `test_meta_agent_model_assignment_and_failure_modes` |
| Provider unavailable / adapter error | Yes | `test_adapters_fail_closed_and_never_execute_code` (`MockModelProvider(fail_with=...)`, `LlamaCppModelAdapter`) |
| Assignment-error deterministic fallback | Yes | `test_orchestrator_budget_exhaustion_and_assignment_failure_fallback` |
| Concurrent orchestration runs | Yes | `test_concurrent_orchestrations_with_routing_and_trace_persistence` |
| Routing-enabled vs. disabled | Yes | `test_orchestrator_integrates_model_assignment_and_preserves_permissions` |
| Trace persistence (`/orchestration/run` -> `/models/traces`) | Yes | `test_concurrent_orchestrations_with_routing_and_trace_persistence` |
| **Inference timeout (`FuturesTimeoutError`)** | **Missing** | **Non-critical for deterministic baseline**, but needed before live provider dispatch to verify `status="TIMEOUT"` and thread behavior |
| **Reservation cleanup on specialist exception** | **Missing** | **Non-critical** (`finally:` is verified by code inspection, not directly fault-injected in a test) |
| **Malformed model output / GPU OOM / Unknown memory** | **Missing** | **Non-critical** while specialists remain deterministic tool-backed; **critical** before enabling live LLM specialist execution |

---

## 8. Research Limitations

- `Phase6Evaluator.evaluate_orchestration_integration` uses reproducible deterministic inputs (`SC-1` fixed state, fixed `trials=10`) and never fabricates hardware memory measurements or conflates mock routing with real LLM inference.
- **Demonstrated in Phase 6.1:** End-to-end deterministic orchestration routing integration, atomic per-run budget reservation/release, fallback resilience under budget exhaustion/assignment failure, and persistent DB trace attribution (`orchestration_run_id`).
- **Unproven:** Real local LLM reasoning quality, real GPU VRAM utilization, and non-mocked latency/accuracy trade-offs (on host: PyTorch is CPU-only, Ollama is not running, `llama_cpp`/`transformers`/`peft`/`bitsandbytes` are not installed).

---

## 9. Safety Verification

- Deterministic aerospace math (`app.domain`, `app.sim`, `app.twin`, `app.safety`) remains pure Python and never imports `app.ai.*`.
- `ExecutionGate` and human-in-the-loop approval remain mandatory (`requires_human_approval=True`).
- `ControlledAgentRegistry` `risk_ceiling="READ"` is preserved across all specialist agents.

---

## 10. Repository Status & Fresh Regression Evidence (`ae99588`)

All checks re-executed freshly on commit `ae99588`:
- **Ruff (`ruff check app tests alembic`):** `All checks passed!`
- **Full Pytest (`pytest -q`):** `419` passed
- **Phase 6 & 6.1 Tests (`pytest tests/test_phase6_models.py tests/test_phase6_1_integration.py -q`):** `11` passed
- **Phase 1 Harness (`validate_phase1.py`):** `15/15` checks passed
- **Phase 2 Harness (`validate_phase2.py`):** `31/31` checks passed
- **Alembic (`alembic upgrade head` & `alembic check`):** Passed (`No new upgrade operations detected.`)
- **Frontend (`npx tsc --noEmit` & `npm run build`):** Passed (`9/9` static pages)
- **GitHub CI (`ae99588`):** `Backend (Python 3.12)` (`push` and `pull_request`) both `completed` / `success`; `CodeRabbit` `skipped`.
- **Working tree note:** Only `frontend/tsconfig.tsbuildinfo` (local Next.js typecheck artifact) was modified prior to this audit, plus this newly created `docs/PHASE_6_1_FINAL_AUDIT.md`.
