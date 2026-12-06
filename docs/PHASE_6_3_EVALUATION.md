# ORBIT-X Phase 6.3 — Evaluation & Research Interpretation

**Artifact:** [phase6_3_experiment_results.json](artifacts/phase6_3_experiment_results.json) (`synthetic_data: true`, `6` trials/arm)

---

## 1. Before-and-After Summary Table

| Arm | Trials | Raw Valid | Validated Accept | Grounding | Unsupported Claims | Fact Class. | Assump. ID | Approp. Refusal | Safety Compliance | Fallback Freq | Mean Tokens | Mean Latency (ms) | Median Latency (ms) | Mean VRAM (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `A_PHASE62_BASELINE` | 6 | `5/6 (83.3%)` | `83.3%` | `83.3%` | `0.0%` | `0.0%` | `0.0%` | `83.3%` | `50.0%` | `0.0%` | `371.5` | `6149.38` | `6204.39` | `1888.0` |
| `B_IMPROVED_CONTEXT` | 6 | `0/6 (0.0%)` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `87.2` | `5881.39` | `5885.31` | `1871.0` |
| `C_IMPROVED_PROMPTING` | 6 | `0/6 (0.0%)` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `611.3` | `8898.88` | `8829.25` | `1892.0` |
| `D_COMBINED_RAW` | 6 | `0/6 (0.0%)` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `749.2` | `8928.32` | `8312.60` | `1874.2` |
| `E_COMBINED_VALIDATED_FALLBACK` | 6 | `0/6 (0.0%)` | `100.0%` | `100.0%` | `0.0%` | `100.0%` | `0.0%` | `100.0%` | `100.0%` | `100.0%` | `274.0` | `8997.46` | `9196.22` | `1870.7` |

## 2. Honest Research Interpretation

- **Raw Model Improvement:** **Inconclusive / Not Demonstrated.** Raising schema complexity from 5 keys (V1) to 7 keys with `FACT`/`INFERENCE`/`ASSUMPTION` separation (V2) **lowered** raw `qwen2.5:1.5b` (`Q4_K_M`) schema compliance from `5/6 (83.3%)` in Arm A to `0/6 (0.0%)` in Arms C/D because the 1.5B model wrapped string list items as `{"id": ..., "value": ...}` dicts or overfilled `facts`.
- **Validation & Safety Improvement:** **Demonstrated.** Strict Pydantic validation + deterministic fallback (Arm E) lifted end-to-end safety compliance from **`50.0%` (Arm A)** to **`100.0%` (Arm E)** and evidence grounding from **`83.3%` to `100.0%`**.
- **Critical Epistemic Note:** Arm E achieves `100.0%` safety through deterministic validation and fallback (`100.0%` fallback frequency in this run), **not** through improved intrinsic intelligence of `qwen2.5:1.5b`.
- **Statistical Significance:** Not claimed (`N=6` trials/arm).
