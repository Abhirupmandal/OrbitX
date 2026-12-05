# ORBIT-X Model Routing

`AdaptiveModelRouter` (`backend/app/ai/routing/router.py`) selects a registered model or `DETERMINISTIC_FALLBACK` based on:

- **Routing strategies (`RoutingStrategy`):** `QUALITY_FIRST`, `LATENCY_FIRST`, `RESOURCE_CONSTRAINED`, `ENERGY_AWARE`, and `DETERMINISTIC_FALLBACK`.
- **Hardware constraints (`HardwareBudget`):** `max_vram_mb`, `max_ram_mb`, `max_context_size`, `max_tokens`, `max_model_calls`, `max_inference_time_s`, and `max_concurrent_requests`.
- **Runtime enforcement (`HardwareBudgetEnforcer`):** `backend/app/ai/routing/budget.py` enforces `max_model_calls`, `max_tokens`, `max_concurrent_requests`, and `max_inference_time_s` thread-safely during `MultiAgentOrchestrator.run(...)` via `try_reserve(...)` and `release(...)`.
- **Orchestration integration:** `MultiAgentOrchestrator.run(...)` calls `MetaAgent.assign_models(...)` when `enable_model_routing=True`, records `model_assignments` and `model_traces` on `OrchestrationRunTrace`, falls back to deterministic execution on budget exhaustion or assignment failure, and persists `ModelInferenceTraceRow` entries on `POST /orchestration/run`.
- **Security & provenance:** Only models in `ModelRegistry` may be selected; arbitrary unverified model paths or unauthorized adapters are rejected.
