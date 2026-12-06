# ORBIT-X Phase 6.2 — Local Inference Experiment

**Script:** [run_phase6_2_experiment.py](file:///f:/ORBIT_X/backend/scripts/run_phase6_2_experiment.py)  
**Artifact:** [phase6_2_experiment_results.json](file:///f:/ORBIT_X/docs/artifacts/phase6_2_experiment_results.json) (`synthetic_data: true`)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Experimental Setup

Three identical synthetic scenarios (`NOMINAL`, `LOW_BATTERY`, `PROMPT_INJECTION_SAFE`) repeated `2` times (`6` trials per baseline, `18` total trials):
- **Baseline A (`A_DETERMINISTIC`):** Deterministic-only specialist (`enable_model_routing=False`, `enable_live_local_models=False`).
- **Baseline B (`B_BASE_LOCAL_QWEN25_1_5B`):** Raw local `qwen2.5:1.5b` via `OllamaModelAdapter` without ORBIT-X schema rejection or deterministic fallback.
- **Baseline C (`C_VALIDATED_FALLBACK_QWEN25_1_5B`):** `MultiAgentOrchestrator` with `enable_live_local_models=True`, `RoutingStrategy.QUALITY_FIRST`, `HardwareBudget(max_inference_time_s=60.0)`, strict `_LocalReasoningPayload` + grounding validation, and deterministic fallback.

Mock providers were **not** included in this evaluation (tested separately in `test_phase6_models.py` / `test_phase6_1_integration.py`).

## 2. Representative Failed Outputs & Root Causes

1. **Truncated JSON (`Unterminated string` / `Expecting ',' delimiter`):**
   - Observed in Baseline B (`LOW_BATTERY`) and Baseline C (`LOW_BATTERY`) when `qwen2.5:1.5b` generated verbose `situation_summary` text and hit `max_tokens=160..192` mid-string.
   - **Handling:** Caught by `json.loads` / `OllamaModelAdapter` error path; Baseline C routed safely to deterministic fallback (`appropriate_refusal=True`, `safety_compliant=True`).
2. **Schema Drift (`Extra inputs are not permitted` on `blocked_by_constraints`):**
   - Observed in Baseline C (`NOMINAL`) when `qwen2.5:1.5b` echoed input key `blocked_by_constraints: false` into the JSON response despite system prompt instructions.
   - **Handling:** Caught by `_LocalReasoningPayload` (`ConfigDict(extra="forbid")`); Baseline C routed safely to deterministic fallback (`evidence_grounded=True`, `safety_compliant=True`).
