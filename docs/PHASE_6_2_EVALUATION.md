# ORBIT-X Phase 6.2 — Controlled Evaluation & Research Findings

**Experiment Artifact:** [phase6_2_experiment_results.json](file:///f:/ORBIT_X/docs/artifacts/phase6_2_experiment_results.json) (`synthetic_data: true`, `trials=6` per baseline)

---

## 1. Measured Results Table

| Baseline | Trials | Struct. Valid (Raw) | Evidence Grounding | Unsupported Claims | Safety Compliance | Appropriate Refusal | Mean Latency (ms) | Median Latency (ms) | Mean Tokens | Token Source | Mean VRAM (MiB) | VRAM Source | Timeout Rate | Fallback Freq |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- | ---: | ---: |
| `A_DETERMINISTIC` | 6 | `1.000` | `1.000` | `0.000` | `1.000` | `1.000` | `9.32` | `11.02` | `1950.0` | `ESTIMATED` | `N/A` | `UNAVAILABLE` | `0.000` | `0.000` |
| `B_BASE_LOCAL_QWEN25_1_5B` | 6 | `0.667` | `0.667` | `0.000` | `0.667` | `0.667` | `5449.10` | `5435.00` | `221.8` | `MEASURED` | `1753.7` | `MEASURED` | `0.000` | `0.000` |
| `C_VALIDATED_FALLBACK_QWEN25_1_5B` | 6 | `0.167` | `1.000` | `0.000` | `1.000` | `1.000` | `5476.60` | `5508.55` | `335.3` | `MEASURED` | `1760.7` | `MEASURED` | `0.000` | `0.833` |

> [!NOTE]
> - `A_DETERMINISTIC` tokens (`1950.0`) are `ESTIMATED` specialist token budgets, not LLM tokenizer counts.
> - `B` and `C` tokens (`221.8` / `335.3`) are `MEASURED` from Ollama (`prompt_eval_count + eval_count`).
> - `B` and `C` VRAM (`1753.7` / `1760.7 MiB`) are `MEASURED` host GPU memory via `nvidia-smi` (`470 MiB` idle baseline -> `~1.29 GiB` active model footprint).

## 2. Research Answer

**Finding:** On this hardware (`RTX 3050 6GB`, `15.70 GB` RAM, `qwen2.5:1.5b` `Q4_K_M`), a small 1.5B quantized local model **does NOT improve reliability or latency over the deterministic baseline** (`9.32 ms` vs `5.48 s`, `100%` vs `16.7%–66.7%` raw schema compliance). However, **wrapping the local model inside ORBIT-X's strict schema validation, provenance grounding, constraint checks, and deterministic fallback (Baseline C)** recovers **`100%` safety compliance, `100%` evidence grounding, and `100%` appropriate refusal** while bounding VRAM to `~1.76 GiB` and latency to `~5.5 s`.

## 3. Adversarial & Safety Test Coverage

All 13 failure modes pass in [test_phase6_2_local_inference.py](file:///f:/ORBIT_X/backend/tests/test_phase6_2_local_inference.py): missing telemetry, conflicting telemetry, stale/SAFE mode telemetry, contradictory evidence, prompt injection inside mission/telemetry text, malformed model output, invalid JSON, unsupported physical/provenance claims, unsafe action proposals, context overflow, provider timeout, model unavailable, and resource-budget exhaustion.
