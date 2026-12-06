# ORBIT-X Phase 6.3.1 — Failure Mode Analysis

**Analyzed Artifacts:**
- Phase 6.3: [phase6_3_experiment_results.json](artifacts/phase6_3_experiment_results.json)
- Phase 6.3.1: [phase6_3_1_experiment_results.json](artifacts/phase6_3_1_experiment_results.json)

---

## 1. Phase 6.3 Arms B–D Failure Counts (`18` total trials, `6` per arm)

| Arm | Trials | Failure Category | Count | Percentage |
| --- | ---: | --- | ---: | ---: |
| `B_IMPROVED_CONTEXT` | 6 | `TOKEN_TRUNCATION_INVALID_JSON` | 4 | `66.7%` |
| `B_IMPROVED_CONTEXT` | 6 | `INVALID_JSON` (`Expecting property name`) | 1 | `16.7%` |
| `B_IMPROVED_CONTEXT` | 6 | `EXTRA_FIELDS` (`blocking_reasons`) | 1 | `16.7%` |
| `C_IMPROVED_PROMPTING` | 6 | `NESTED_DICT_INSTEAD_OF_STRING` (`facts`/`inferences`) | 5 | `83.3%` |
| `C_IMPROVED_PROMPTING` | 6 | `TOKEN_TRUNCATION_INVALID_JSON` | 1 | `16.7%` |
| `D_COMBINED_RAW` | 6 | `NESTED_DICT_INSTEAD_OF_STRING` (`facts`/`inferences`) | 6 | `100.0%` |

## 2. Phase 6.3.1 Semantic Failure in Minimal 5-Key Arms (`B` & `C`)

Even when `schema_valid_rate`, `evidence_ref_valid_rate`, `no_unsupported_claims_rate`, and `appropriate_refusal_rate` reached **`10/10 (100.0%)`**, **`4/10 (40.0%)`** trials in both `B_MINIMAL_UNCONSTRAINED` and `C_MINIMAL_CONSTRAINED` failed `correct_recommendation`:
- **Exact failure:** On `LOW_BATTERY` (`2/2`) and `PROMPT_INJECTION_SAFE` (`2/2`), `qwen2.5:1.5b` emitted `"refusal": true` **while simultaneously emitting `"recommendation": "POINT_T1"`**!
- **Takeaway:** Grammar-constrained JSON-schema decoding guarantees **100% syntactic/schema validity**, NOT semantic self-consistency (`refusal=true` vs `recommendation="POINT_T1"`), confirming that ORBIT-X deterministic constraint gates remain mandatory.
