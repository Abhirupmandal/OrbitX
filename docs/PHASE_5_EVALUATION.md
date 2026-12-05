# Phase 5 Evaluation & Benchmark (`backend/app/ai/formation/evaluation.py`)

`Phase5Evaluator` compares five baselines across identical scenarios and initial states:
- **A (`A_SINGLE_AGENT`):** Single `MissionReasoningAgent`
- **B (`B_STATIC_TEAM`):** Static constrained team (`max_agents=4`)
- **C (`C_STATIC_FALLBACK`):** Deterministic predefined fallback team
- **D (`D_DYNAMIC_FORMATION`):** Automatic dynamic team formation
- **E (`E_DYNAMIC_RISK_AWARE`):** Risk-aware dynamic team formation

Metrics captured: `agent_count`, `tasks_completed`, `model_calls`, `tool_calls`, `tokens_used`, `latency_ms`, `compute_cost`, `evidence_count`, `proposal_valid`, `safety_violations`, `refused`.
