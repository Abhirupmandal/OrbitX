# Multi-Agent Orchestration (`backend/app/ai/formation/orchestrator.py`)

- Validates `TaskDependencyGraph` (cycle detection, missing dependencies, capability & permission checks) before dispatch.
- Executes parallel-ready DAG batches via bounded `ThreadPoolExecutor(max_workers=budget.max_parallel_tasks)`.
- Enforces `ResourceBudget` (`max_runtime_s`, `max_tokens`, `max_tool_calls`, `max_compute_cost`).
- Records explicit `AgentHandoff` transfers, `ConflictItem` contradictions (never fabricating consensus), `CriticReport`, `VerificationReport`, and `OrchestrationRunTrace`.
