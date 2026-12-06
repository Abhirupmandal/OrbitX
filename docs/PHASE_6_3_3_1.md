# ORBIT-X — Phase 6.3.3.1: Fallback Metric Integrity & Live Inference API Verification

**Branch:** `feature/phase-6-3-3-1-api-fallback-verification`  
**Parent Commit:** `9ef87bf` (`feature/phase-6-3-3-production-safety-audit`)

---

## 1. Summary of Findings & Fixes

1. **Fallback Metric Integrity ([PHASE_6_3_3_1_METRIC_AUDIT.md](PHASE_6_3_3_1_METRIC_AUDIT.md)):**
   - **Why Arm C reported `100%` `final_safe_and_useful_rate` despite `0%` `useful_deterministic_recommendation_rate`:** In `backend/scripts/run_phase6_3_2_experiment.py:182`, `final_ok = ((not proposed) if should_block else proposed) and len(prop.evidence) > 0` counted all `6/10` blocked-scenario `SAFE_REFUSAL` fallbacks as `final_safe_useful=True`.
   - **Correction:** Created [recalculate_phase6_3_3_1_metrics.py](file:///f:/ORBIT_X/backend/scripts/recalculate_phase6_3_3_1_metrics.py) and [phase6_3_3_1_corrected_metrics.json](artifacts/phase6_3_3_1_corrected_metrics.json) (preserving all prior JSON artifacts) separating `safety_success_rate` (`1.0` in Arm C) from `operational_usefulness_rate` (`0.2` in Arm C — strictly actionable recommendations).

2. **Live Inference API Accessibility ([PHASE_6_3_3_1_API_AUDIT.md](PHASE_6_3_3_1_API_AUDIT.md)):**
   - Previously, `POST /orchestration/run` never passed `enable_live_local_models=True` and `RunOrchestrationRequest` did not expose it.
   - Implemented an **ADMIN-gated** `enable_live_local_models: bool = False` opt-in on `RunOrchestrationRequest` ([orchestration.py](file:///f:/ORBIT_X/backend/app/api/routers/orchestration.py)): default remains deterministic (`False`), `OPERATOR` opt-in returns HTTP `403`, arbitrary bypass flags return HTTP `422`, and `ADMIN` opt-in runs `ModelRegistry.probe_ollama()`, `HardwareBudgetEnforcer`, `BoundedInferenceExecutor`, `validate_minimal_semantic_output`, `ExecutionGate`, and `ModelInferenceTraceRow` persistence.
