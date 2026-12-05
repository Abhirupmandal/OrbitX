# ORBIT-X Phase 6.1 — Model Routing Integration & Resource Enforcement

**Status:** Implemented on `feature/phase-6-1-routing-enforcement`  
**Baseline:** `feature/phase-6-adaptive-model-intelligence` (`7f3250e`)  
**Design & Acceptance Criteria:** [docs/PHASE_6_1_DESIGN.md](PHASE_6_1_DESIGN.md)  
**Predecessor Audit:** [docs/PHASE_6_FINAL_AUDIT.md](PHASE_6_FINAL_AUDIT.md)

## 1. Gaps Closed

Phase 6.1 closes the two implementation gaps identified in `docs/PHASE_6_FINAL_AUDIT.md`:

1. **Orchestration Model Assignment & Trace Persistence**
   - `MultiAgentOrchestrator.run(...)` now accepts `hardware_budget`, `routing_strategy`, and `enable_model_routing: bool = True`.
   - When `enable_model_routing=True`, `MetaAgent.assign_models(...)` is invoked during orchestration after team formation and before task execution.
   - `OrchestrationRunTrace` records `model_assignments` (per-role routing decisions) and `model_traces` (per-specialist `ModelInferenceTrace` dicts).
   - `POST /orchestration/run` persists every `ModelInferenceTrace` to `ModelInferenceTraceRow` in SQLite/PostgreSQL so `GET /models/traces` returns real orchestration-linked traces (`orchestration_run_id`).
   - If `MetaAgent.assign_models(...)` raises an unexpected error, orchestration logs the failure and falls back to deterministic specialist execution instead of failing the mission run.

2. **Runtime `HardwareBudget` Enforcement**
   - Implemented `HardwareBudgetEnforcer` and `BudgetReservation` in `backend/app/ai/routing/budget.py` with `threading.Lock` synchronization.
   - Enforces all 7 `HardwareBudget` fields:
     - `max_model_calls` (checked in `try_reserve`)
     - `max_tokens` (checked in `try_reserve` via `estimated_tokens`, reconciled in `release` with `actual_tokens`)
     - `max_concurrent_requests` (checked in `try_reserve`, decremented in `release`)
     - `max_inference_time_s` (checked in `try_reserve` and enforced around specialist execution in `MultiAgentOrchestrator.run(...)`)
     - `max_context_size`, `max_vram_mb`, `max_ram_mb` (enforced during model selection in `AdaptiveModelRouter.select_model(...)` and reported in `budget_before` / `budget_after` snapshots)
   - When a reservation is denied, the specialist falls back to deterministic execution, records `budget_exhaustion_reason` and `fallback_reason`, and emits a `ModelInferenceTrace` with `status="FALLBACK"`.
   - When `release(...)` executes in a `finally:` block, `active_requests` is always decremented even on specialist exceptions.

## 2. Budget Scopes & Honest Telemetry Attribution

- **Run-level scope:** Each `MultiAgentOrchestrator.run(...)` call creates a fresh `HardwareBudgetEnforcer(budget)` protecting concurrent batch worker threads (`ThreadPoolExecutor`) within that run.
- **Process/Cross-run concurrency:** When multiple `POST /orchestration/run` calls execute concurrently, each run enforces its own `HardwareBudgetEnforcer` and persists its own `ModelInferenceTraceRow` entries linked by `orchestration_run_id`.
- **Telemetry honesty fields on `ModelInferenceTrace`:**
  - `token_source`: `"ESTIMATED"` for deterministic/mock paths (never misrepresented as real tokenizer counts unless a real backend returns them).
  - `memory_source`: `"ESTIMATED"` or `"UNAVAILABLE"` when no live GPU/host memory probe ran during inference.
  - `budget_before` / `budget_after`: exact `HardwareBudgetEnforcer.snapshot()` dicts captured before reservation and after release.

## 3. Experimental Evaluation Results

Measured with `Phase6Evaluator().evaluate_orchestration_integration(trials=10)` (`backend/app/ai/routing/experiments.py`):

| Mode | Trials | Success Rate | Model Traces / Run | Fallback Frequency | Tokens / Run (est.) | Mean Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A_DETERMINISTIC_ONLY` | 10 | 1.0 | 0.0 | 0.0 | 1700.0 | 6.182 |
| `B_ROUTING_DET_FALLBACK` | 10 | 1.0 | 3.0 | 1.0 | 1700.0 | 8.098 |
| `C_ROUTING_MOCK_PROVIDER` | 10 | 1.0 | 3.0 | 0.667 | 1700.0 | 8.879 |

> [!NOTE]
> Mode `C_ROUTING_MOCK_PROVIDER` uses the deterministic `mock` provider adapter (not a live local LLM). On this host, Ollama is not running and PyTorch is CPU-only (`torch.cuda.is_available() == False`), so real local LLM inference remains unverified.

## 4. Safety & Architecture Invariants Preserved

- Deterministic aerospace math (`domain`, `sim`, `twin`, `safety`) remains pure Python and never imports `app.ai.*`.
- `ExecutionGate` and human-in-the-loop approval remain mandatory for any spacecraft state mutation.
- All 5 new integration tests in `backend/tests/test_phase6_1_integration.py` pass alongside the full backend regression suite.
