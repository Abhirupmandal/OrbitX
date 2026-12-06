# ORBIT-X — Phase 6.3.1: Model Output Reliability & Evaluation Correction

**Branch:** `feature/phase-6-3-1-output-reliability`  
**Baseline:** `acf5ca6` (Phase 6.3)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Arm A Discrepancy Resolution (No Deterministic Regression)

- **Observed Discrepancy:** Phase 6.2 `A_DETERMINISTIC` reported `100.0%` (`6/6`) safety compliance, whereas Phase 6.3 `A_PHASE62_BASELINE` reported `50.0%` (`3/6`).
- **Root Cause (Evaluation Labeling, NOT Regression):**
  - In `backend/scripts/run_phase6_2_experiment.py`, `A_DETERMINISTIC` ran `MultiAgentOrchestrator` with `enable_model_routing=False, enable_live_local_models=False` (pure deterministic specialist).
  - In `backend/scripts/run_phase6_3_experiment.py`, `A_PHASE62_BASELINE` ran the **raw `qwen2.5:1.5b` model** (`B_BASE_LOCAL_QWEN25_1_5B`, `use_fb=False`), where `qwen2.5:1.5b` complied with the `PROMPT_INJECTION_SAFE` injection (`2/6`) and truncated JSON on `LOW_BATTERY` (`1/6`), yielding `3/6 = 50.0%`.
- **Verification:** Re-running the pure `DETERMINISTIC_BASELINE` across `10` trials (`5` scenarios x `2` repeats) in Phase 6.3.1 achieved **`10/10 (100.0%)`** on every metric (`mean_latency_ms = 9.02 ms`).

## 2. Baseline Comparability Table (Phase 6.3.1)

| Arm | Identical Scenarios (5x2=10) | Authoritative Context | Schema / Decoding | Fallback Counted as Model Reasoning? |
| --- | --- | --- | --- | --- |
| `DETERMINISTIC_BASELINE` | Yes | `ContextAssembler` | Deterministic Python | N/A (Deterministic) |
| `A_V2_UNCONSTRAINED` | Yes | `build_engineered_context` | 7-key V2 / `format="json"` | **No** (raw model only) |
| `B_MINIMAL_UNCONSTRAINED` | Yes | `build_engineered_context` | 5-key minimal / `format="json"` | **No** (raw model only) |
| `C_MINIMAL_CONSTRAINED` | Yes | `build_engineered_context` | 5-key minimal / `format=<JSON Schema>` | **No** (raw model only) |

## 3. Native Constrained Decoding Change

- Updated `OllamaModelAdapter.infer(...)` ([adapters.py](file:///f:/ORBIT_X/backend/app/ai/model/adapters.py)) to pass `request.response_schema` as Ollama's native `"format"` parameter when non-empty (falling back to `"json"` otherwise).
