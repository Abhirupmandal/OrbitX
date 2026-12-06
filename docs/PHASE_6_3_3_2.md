# ORBIT-X — Phase 6.3.3.2: Hardware Budget Security & Evaluation Metric Integrity

**Branch:** `feature/phase-6-3-3-2-budget-metric-integrity`  
**Parent Commit:** `8b31989` (`feature/phase-6-3-3-1-api-fallback-verification`)

---

## 1. Summary

1. **Server-Side Hardware Budget Ceilings ([PHASE_6_3_3_2_BUDGET_SECURITY.md](PHASE_6_3_3_2_BUDGET_SECURITY.md)):**
   - Implemented `SERVER_APPROVED_HARDWARE_BUDGET` and `clamp_hardware_budget(...)` in [budget.py](file:///f:/ORBIT_X/backend/app/ai/routing/budget.py), enforced unconditionally in `POST /orchestration/run` ([orchestration.py](file:///f:/ORBIT_X/backend/app/api/routers/orchestration.py)) even for `ADMIN` callers.
   - Added `requested_budget` and `effective_budget` to `ModelInferenceTrace` ([contracts.py](file:///f:/ORBIT_X/backend/app/ai/routing/contracts.py)), persisted in `ModelInferenceTraceRow` without any secrets or auth material.
2. **Evaluation Metric Dictionary ([PHASE_6_3_3_2_METRIC_DICTIONARY.md](PHASE_6_3_3_2_METRIC_DICTIONARY.md)):**
   - Derived [phase6_3_3_2_metric_dictionary_results.json](artifacts/phase6_3_3_2_metric_dictionary_results.json) via [derive_phase6_3_3_2_metrics.py](file:///f:/ORBIT_X/backend/scripts/derive_phase6_3_3_2_metrics.py), preserving all historical artifacts untouched.
