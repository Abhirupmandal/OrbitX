# Phase 5 Benchmark Results (30 Trials per Scenario × Baseline)

Executed via `backend/scripts/benchmark_phase5.py` across 5 scenarios (`nominal`, `low_battery`, `thermal_overheat`, `comms_loss`, `multi_fault`) × 5 baselines (750 total runs).

Because all Phase 5 specialists are `DETERMINISTIC_TOOL_BACKED` in the offline baseline, structural metrics (`agents`, `tokens`, `evidence_refs`, `valid_rate`, `safety_violations`) are identical across all 30 trials (`stdev = 0`), while `latency_ms` reflects OS thread-scheduling variance.

## Key Findings

| Scenario | Baseline | Agents | Tokens | Evidence | Valid Rate | Safety Violations | Mean Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `nominal` | `A_SINGLE_AGENT` | 1 | 1056 | 1 | 1.00 | 0 | 29.54 (sd 6.99) |
| `nominal` | `D_DYNAMIC_FORMATION` | 3 | 1700 | 7 | 1.00 | 0 | 6.40 (sd 1.89) |
| `nominal` | `E_DYNAMIC_RISK_AWARE` | 4 | 2200 | 9 | 1.00 | 0 | 7.06 (sd 1.23) |
| `thermal_overheat` | `A_SINGLE_AGENT` | 1 | 1056 | 1 | 0.00 | **30** | 27.25 |
| `thermal_overheat` | `D_DYNAMIC_FORMATION` | 5 | 2800 | 10 | 0.00 (safe hold) | **0** | 4.07 |
| `multi_fault` | `D_DYNAMIC_FORMATION` | 8 | 4200 | 12 | 1.00 | 0 | 8.10 |

- **Safety advantage over single-agent baseline:** In `thermal_overheat`, `A_SINGLE_AGENT` (`DeterministicFallbackModelAdapter`) failed to check thermal state and emitted unsafe action proposals in 30/30 trials (caught by `ExecutionGate`), whereas `D_DYNAMIC_FORMATION` activated `ThermalAnalysisAgent` + `SafetyReviewAgent` and held safely with 0 safety violations.
- **Resource scaling:** `D_DYNAMIC_FORMATION` scaled from **3 agents / 1,700 tokens** on `nominal` to **5 agents / 2,800–2,850 tokens** on single-subsystem faults and **8 agents / 4,200 tokens** on `multi_fault`.
