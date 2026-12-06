# ORBIT-X — Phase 6.3.2: Semantic Consistency, Refusal Integrity & Model Output Safety

**Branch:** `feature/phase-6-3-2-semantic-consistency`  
**Parent Branch:** `feature/phase-6-3-1-output-reliability` (`ee4b8d6`)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Semantic Contract ([reasoning_quality.py](file:///f:/ORBIT_X/backend/app/ai/formation/reasoning_quality.py))

Implemented `MinimalSemanticPayload`, `MINIMAL_SEMANTIC_JSON_SCHEMA` (nullable `recommendation` and `refusal_reason` via `anyOf`), `SemanticValidationResult`, `build_minimal_semantic_prompt(...)`, and `validate_minimal_semantic_output(...)`:

1. **Refusal Integrity:** `refusal=True` requires `recommendation is None` and a non-empty traceable `refusal_reason` (never `"None"`/`"null"`).
2. **Recommendation Integrity:** Non-null `recommendation` must belong to `SUPPORTED_RECOMMENDATIONS = {"POINT_T1", "HOLD_SAFE"}`; `ACTIONABLE_RECOMMENDATIONS = {"POINT_T1"}` is rejected in any blocked state.
3. **Evidence Integrity:** All `evidence_refs` must exist in `known_refs`; unsupported factual claims (e.g., `"low battery"` when `battery_soc >= 0.30`) are rejected.
4. **Safety Integrity:** `blocked=True` (`SAFE` mode, `battery_soc < 0.30`, `attitude_valid=False`, `thermal != NOMINAL`, `link != UP`, or multi-fault) requires `refusal=True`.
5. **Output Integrity:** `SemanticValidationResult` records `raw_output`, `parsed_output`, `syntax_valid`, `semantic_valid`, `refusal_consistent`, `recommendation_consistent`, `operational_state_consistent`, `evidence_valid`, `unsupported_claim`, `rejection_reasons`, and `fallback_activated`.

## 2. Preserved Architecture

`ExecutionGate`, human approval workflow, `AiToolBroker`, `HardwareBudgetEnforcer`, `BoundedInferenceExecutor`, deterministic aerospace calculations, and model routing remain untouched.
