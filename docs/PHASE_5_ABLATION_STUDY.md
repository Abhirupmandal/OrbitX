# Phase 5 Ablation Study (`multi_fault` Scenario)

Measured by disabling one component at a time in `MultiAgentOrchestrator` (`backend/scripts/benchmark_phase5.py`):

| Variant | Agents | Tasks | Tokens | Evidence Refs | Critic | Verification | Team Status | Safety Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `full_dynamic` | 8 | 8 | 4200 | 12 | Yes | Yes | `COMPLETED` | `PASSED` |
| `no_dynamic_fallback` (`FALLBACK`) | 4 | 4 | 2150 | 8 | Yes | Yes | `COMPLETED` | `PASSED` |
| `no_risk_aware_minimal` (`MINIMAL`) | 8 | 8 | 4200 | 12 | Yes | Yes | `COMPLETED` | `PASSED` |
| `resource_constrained_4` (`max_agents=4`) | 4 | 4 | 2350 | 9 | Yes | Yes | `COMPLETED` | `PASSED` |
| `no_critic` (`enable_critic=False`) | 8 | 8 | 4200 | 12 | No | Yes | `COMPLETED` | `PASSED` |
| `no_verification` (`enable_verification=False`) | 8 | 8 | 4200 | 12 | Yes | No | `COMPLETED` | `PASSED` |
| `no_adaptive_revision` | 8 | 8 | 4200 | 12 | Yes | Yes | `COMPLETED` | `PASSED` |

- Disabling dynamic formation (`FALLBACK`) or capping to 4 agents (`resource_constrained_4`) halves token usage (2,150–2,350 vs 4,200) at the cost of losing subsystem specialist evidence (8–9 refs vs 12).
- `CriticAgent` and `VerificationAgent` add zero token overhead in the deterministic specialist baseline while providing structural, provenance, and contradiction checks prior to `ExecutionGate`.
