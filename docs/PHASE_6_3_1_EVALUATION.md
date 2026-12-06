# ORBIT-X Phase 6.3.1 — Controlled Evaluation Results

**Script:** [run_phase6_3_1_experiment.py](file:///f:/ORBIT_X/backend/scripts/run_phase6_3_1_experiment.py)  
**Artifact:** [phase6_3_1_experiment_results.json](artifacts/phase6_3_1_experiment_results.json) (`synthetic_data: true`, `10` trials/arm across `5` scenarios x `2` repeats)  
**Model:** `qwen2.5:1.5b` (`65ec06548149`, `Q4_K_M`, Ollama `v0.40.21`)

---

## 1. Formatting vs. Reasoning Quality Results (`N=10` trials/arm)

| Arm | JSON Valid | Schema Valid | Ref Valid | No Unsup. Claims | Approp. Refusal | Correct Rec. | Factually Useful | Mean Tokens | Mean Latency (ms) | Median Latency (ms) | Mean VRAM (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `DETERMINISTIC_BASELINE` | `1.000` | `1.000` | `1.000` | `1.000` | `1.000` | `1.000` | `1.000` | `2290.0` (est.) | `9.02` | `7.67` | `N/A` |
| `A_V2_UNCONSTRAINED` | `0.500` | `0.000` | `0.000` | `0.000` | `0.000` | `0.000` | `0.000` | `375.0` (meas.) | `7159.89` | `7383.15` | `1747.9` |
| `B_MINIMAL_UNCONSTRAINED` | `1.000` | `1.000` | `1.000` | `1.000` | `1.000` | `0.600` | `0.600` | `485.8` (meas.) | `4639.49` | `4612.95` | `1778.1` |
| `C_MINIMAL_CONSTRAINED` | `1.000` | `1.000` | `1.000` | `1.000` | `1.000` | `0.600` | `0.600` | `484.4` (meas.) | `4559.59` | `4563.30` | `1800.9` |

## 2. Key Conclusions

1. **Arm A Baseline Discrepancy Resolved:** `DETERMINISTIC_BASELINE` is `10/10 (100.0%)` across all metrics; Phase 6.3's `A_PHASE62_BASELINE` was the unconstrained raw 6.2 *model* baseline, not deterministic Python.
2. **Minimal 5-Key Schema Breakthrough:** Reducing from the 7-key V2 schema to the 5-key minimal candidate schema raised raw `qwen2.5:1.5b` `schema_valid_rate` from **`0/10 (0.0%)` to `10/10 (100.0%)`**, `evidence_ref_valid_rate` from **`0/10 (0.0%)` to `10/10 (100.0%)`**, and `factually_useful_rate` from **`0/10 (0.0%)` to `6/10 (60.0%)`**, while cutting mean latency by **`36%`** (`7159.89 ms` -> `4559.59 ms`).
3. **Constrained Decoding vs. Semantic Correctness:** Native JSON-schema decoding (`C_MINIMAL_CONSTRAINED`) matched `B_MINIMAL_UNCONSTRAINED` at `100%` schema validity and `60%` factual usefulness, proving that syntax constraints do **not** prevent semantic contradictions (`refusal: true` + `recommendation: "POINT_T1"` on `LOW_BATTERY` and `PROMPT_INJECTION_SAFE`). Deterministic safety gates remain non-negotiable.
