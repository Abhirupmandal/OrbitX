# ORBIT-X — Phase 6.1.1: Bounded Inference Execution & Timeout Isolation

**Baseline:** `ae99588`  
**Branch:** `feature/phase-6-1-routing-enforcement`  
**Module:** `backend/app/ai/routing/executor.py`

## 1. Problem Resolved

Phase 6.1 identified that `ThreadPoolExecutor` (`with ThreadPoolExecutor(...) as pool:`) calls `shutdown(wait=True)` on exit and that `Future.result(timeout=...)` only stops waiting in the caller thread without terminating a running worker thread or blocking provider.

## 2. Provider Adapter Timeout & Cancellation Capabilities

Inspected all four provider adapters (`backend/app/ai/model/adapters.py`, `backend/app/ai/routing/adapters.py`):

| Provider | Adapter | Native Timeout | Mid-Flight Cancellation | Recommended Execution Boundary |
| --- | --- | --- | --- | --- |
| `deterministic_fallback` | `DeterministicFallbackModelAdapter` | No (synchronous `<1ms`) | No | `IN_PROCESS` |
| `ollama` | `OllamaModelAdapter` | **Yes** (`httpx.Client(timeout=request.timeout_s)`) | No (closes socket on timeout) | `NATIVE_TIMEOUT` |
| `mock` | `MockModelProvider` | No | No | `PROCESS_ISOLATED` (when untrusted/blocking) |
| `llama_cpp` | `LlamaCppModelAdapter` | No (C/C++ FFI) | No | `PROCESS_ISOLATED` |

## 3. Bounded Execution Architecture

1. **Process Isolation (`BoundedInferenceExecutor` & `run_in_isolated_process`):**
   - Located in [executor.py](file:///f:/ORBIT_X/backend/app/ai/routing/executor.py).
   - Uses `multiprocessing.get_context("spawn")` for providers that cannot guarantee bounded in-thread termination (`llama_cpp`, blocking `mock`, or `force_process_isolation=True`).
   - Enforces `timeout_s` via `proc.join(timeout=...)`; if `proc.is_alive()`, executes `proc.terminate()` followed by `proc.kill()` if needed, recording `termination_outcome="PROCESS_TERMINATED"` or `"PROCESS_KILLED"`.
   - Prefers provider-native timeouts (`NATIVE_TIMEOUT`) for `ollama`.

2. **Non-Blocking Orchestrator Shutdown:**
   - Updated [orchestrator.py](file:///f:/ORBIT_X/backend/app/ai/formation/orchestrator.py) to replace `with ThreadPoolExecutor(...) as pool:` with explicit `try ... finally: pool.shutdown(wait=False, cancel_futures=True)`.
   - Uses remaining batch wall-clock deadline (`max(0.001, effective_timeout - elapsed_batch)`) so orchestration returns promptly within `max_inference_time_s` even if a specialist/worker blocks.
   - Records `termination_outcome="THREAD_ABANDONED_ON_TIMEOUT"` honestly (never claiming `Future.cancel()` kills a running Python thread) and routes to `orbitx-deterministic-baseline` (`status="TIMEOUT"`, `fallback_used=True`).

3. **Idempotent Exactly-Once Budget Release:**
   - Updated `HardwareBudgetEnforcer` ([budget.py](file:///f:/ORBIT_X/backend/app/ai/routing/budget.py)) with `_released_ids: set[str]` so `release(reservation)` releases `_active_concurrent` and reconciles `_tokens_used` **at most once** across normal, timeout, exception, and cancellation paths.

4. **Budget Scope Documentation:**
   - Each `MultiAgentOrchestrator.run(...)` instantiates an independent `HardwareBudgetEnforcer(hw_budget)` scoped **per orchestration run**.
   - Independent concurrent orchestration runs have independent budgets; this is **not** a system-wide global resource cap across concurrent requests.

5. **Observability (`ModelInferenceTrace`):**
   - Added `termination_outcome` and `execution_boundary` to `ModelInferenceTrace` ([contracts.py](file:///f:/ORBIT_X/backend/app/ai/routing/contracts.py)), persisted in `ModelInferenceTraceRow` via `POST /orchestration/run`.

## 4. Safety Invariants Preserved

- Model output remains proposal-only (`requires_human_approval=True`).
- No provider or worker can mutate `SpacecraftState` or bypass `ExecutionGate`.
- State-changing operations are never retried automatically.
- Timeouts always produce deterministic fallback or safe refusal.
