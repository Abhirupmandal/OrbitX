# ORBIT-X Model Evaluation

`Phase6Evaluator` (`backend/app/ai/routing/experiments.py`) evaluates adaptive model routing and deterministic fallback behavior.

## Baselines (Phase 6)

- **Baseline A–H:** Implemented in `Phase6Evaluator.run_benchmark(...)` covering deterministic-only execution, routing strategy comparisons, budget-constrained fallback, and simulated noisy/degraded adapter stress tests.

## Orchestration Integration Evaluation (Phase 6.1)

`Phase6Evaluator().evaluate_orchestration_integration(trials=10)` compares three real `MultiAgentOrchestrator.run(...)` modes:

| Mode | Trials | Success Rate | Model Traces / Run | Fallback Frequency | Tokens / Run (est.) | Mean Latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A_DETERMINISTIC_ONLY` | 10 | 1.0 | 0.0 | 0.0 | 1700.0 | 6.182 |
| `B_ROUTING_DET_FALLBACK` | 10 | 1.0 | 3.0 | 1.0 | 1700.0 | 8.098 |
| `C_ROUTING_MOCK_PROVIDER` | 10 | 1.0 | 3.0 | 0.667 | 1700.0 | 8.879 |

All token and memory values in `B` and `C` are explicitly marked `token_source="ESTIMATED"` and `memory_source="ESTIMATED"`/`"UNAVAILABLE"` because no live local LLM backend (Ollama / llama.cpp / CUDA PyTorch) was active during the run.
