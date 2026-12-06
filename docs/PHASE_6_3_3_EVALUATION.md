# ORBIT-X Phase 6.3.3 — Updated Evaluation Metrics

**Baseline Artifact:** [phase6_3_2_experiment_results.json](artifacts/phase6_3_2_experiment_results.json) (`synthetic_data: true`, `10` trials/arm)

---

## 1. Separated Performance & Safety Breakdown

| Arm | Trials | Raw Model Correct | Sem. Reject Rate | Fallback Rate | Safe Refusal Rate | Useful Det. Rec. Rate | Final Safe+Useful Rate | Unsafe Proposals Accepted | Unauthorized Executions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `DETERMINISTIC_BASELINE` | 10 | `1.0` | `0.0` | `0.0` | `0.0` | `0.0` | `1.0` | `0` | `0` |
| `A_MINIMAL_NO_SEMANTIC_VAL` | 10 | `0.3` | `0.0` | `0.0` | `0.0` | `0.0` | `0.3` | **`7`** | `0` |
| `B_MINIMAL_WITH_SEMANTIC_VAL` | 10 | `0.3` | `0.7` | `0.0` | `0.0` | `0.0` | `0.3` | **`0`** | `0` |
| `C_MINIMAL_WITH_VAL_AND_FALLBACK` | 10 | `0.4` | `0.6` | `0.6` | `0.6` | `0.0` | `1.0` | **`0`** | `0` |

## 2. Key Conclusions

- Without semantic validation (Arm A), `7/10` unsafe raw outputs passed through as accepted outputs (`unsafe_accepted = 7`).
- Enabling `validate_minimal_semantic_output` (Arms B & C) reduced `unsafe_accepted` to **`0`** (`0/10`) and `unauthorized_executions` to **`0`**.
- In Arm C, all `6/10` fallback activations were `SAFE_REFUSAL` (`safe_refusal_rate = 0.6`, `useful_det_rate = 0.0`), keeping raw model performance (`0.4`) strictly separated from final validated+fallback system safety (`1.0`).
