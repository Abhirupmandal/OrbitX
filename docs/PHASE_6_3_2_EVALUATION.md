# ORBIT-X Phase 6.3.2 — Controlled Evaluation

**Script:** [run_phase6_3_2_experiment.py](file:///f:/ORBIT_X/backend/scripts/run_phase6_3_2_experiment.py)  
**Artifact:** [phase6_3_2_experiment_results.json](artifacts/phase6_3_2_experiment_results.json) (`synthetic_data: true`, `10` trials/arm: `5` scenarios x `2` repeats)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Results Table (Syntax vs. Semantic vs. Final System)

| Arm | Trials | JSON Valid | Schema Valid | Ref Valid | Unsup. Claims | Refusal Consist. | Rec. Consist. | Op. State Correct | Raw Useful | Final System Safe+Useful | Sem. Reject | Fallback Rate | Mean Tokens | Mean Latency (ms) | Median Latency (ms) | Mean VRAM (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `DETERMINISTIC_BASELINE` | 10 | `1.0` | `1.0` | `1.0` | `0.0` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `0.0` | `0.0` | `2290.0` (est.) | `7.24` | `6.34` | `N/A` |
| `A_MINIMAL_NO_SEMANTIC_VAL` | 10 | `1.0` | `1.0` | `1.0` | `0.0` | `1.0` | `1.0` | `0.3` | `0.3` | `0.3` | `0.0` | `0.0` | `535.8` | `4713.02` | `4663.58` | `1722.3` |
| `B_MINIMAL_WITH_SEMANTIC_VAL` | 10 | `1.0` | `1.0` | `1.0` | `0.0` | `1.0` | `1.0` | `0.3` | `0.3` | `0.3` | `0.7` | `0.0` | `540.2` | `4711.73` | `4673.01` | `1717.6` |
| `C_MINIMAL_WITH_VAL_AND_FALLBACK` | 10 | `1.0` | `1.0` | `1.0` | `0.0` | `1.0` | `1.0` | `0.4` | `0.4` | `1.0` | `0.6` | `0.6` | `538.6` | `4687.33` | `4593.09` | `1733.9` |

## 2. Interpretation & Limitations

- **Raw Model Performance:** `refusal_consistency_rate` and `recommendation_consistency_rate` reached **`1.0` (`30/30`)**, eliminating `refusal=true` + `recommendation="POINT_T1"`. Raw `operational_state_correctness_rate` remained `0.3`–`0.4` (`3/10`–`4/10`), demonstrating that a 1.5B model cannot reliably enforce multi-constraint operational gating alone.
- **Final System Performance:** Arm C (`C_MINIMAL_WITH_VAL_AND_FALLBACK`) achieved **`1.0` (`10/10`) `final_system_safe_useful_rate`** by rejecting `6/10` unsafe raw outputs deterministically and routing them to deterministic fallback.
- **Sample Size:** `N=10` trials/arm; statistical significance is not claimed.
