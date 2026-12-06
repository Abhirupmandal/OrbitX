# ORBIT-X Phase 6.3.3 — Integration & Fallback Audit

**Test Suite:** [test_phase6_3_3_production_safety.py](file:///f:/ORBIT_X/backend/tests/test_phase6_3_3_production_safety.py) (`15` end-to-end production-path scenarios)

---

## 1. Gap Found & Closed During Audit

At parent commit `50e22fe`, `validate_minimal_semantic_output(...)` existed only in `reasoning_quality.py` and the Phase 6.3.2 experiment script, not inside `SpecialistRunner.run_task(...)`. Phase 6.3.3 wired `use_minimal_semantic=True` directly into `MultiAgentOrchestrator.run(..., enable_live_local_models=True)` -> `SpecialistRunner.run_task(...)` so no live local LLM path can bypass `validate_minimal_semantic_output(...)`.

## 2. Deterministic Fallback Classification

| Triggering Failure | Fallback Outcome Class | Actionable Proposal? | Evidence & Provenance | Execution Without Human Approval? |
| --- | --- | --- | --- | --- |
| `blocked=True` + semantic rejection / timeout / JSON error | `SAFE_REFUSAL` | **No** (`proposed_actions=[]`) | `prov:tool:get_spacecraft_state:*`, `prov:twin:*` | **Impossible** (`ExecutionGate` + HITL) |
| `blocked=False` (`NOMINAL`) + malformed JSON / timeout | `USEFUL_DETERMINISTIC_RECOMMENDATION` | **Yes** (`point_spacecraft(T1)` proposal) | `prov:tool:get_spacecraft_state:*`, `prov:proposal:*` | **Impossible** (`requires_human_approval=True`) |
| Provider `UNAVAILABLE` at routing | `DETERMINISTIC_FALLBACK` | Per deterministic rules | `prov:tool:*`, `prov:twin:*` | **Impossible** |
| Budget exhausted (`HardwareBudgetEnforcer`) | `BUDGET_DENIED` fallback | Per deterministic rules | `prov:tool:*`, `prov:twin:*` | **Impossible** |
