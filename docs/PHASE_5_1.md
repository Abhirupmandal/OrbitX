# ORBIT-X Phase 5.1 — Dynamic Intelligence Validation & Orchestration Hardening

**Status:** COMPLETE (Audit + Targeted Hardening + Research Validation)  
**Branch:** `feature/phase-5-1-research-validation`

## 1. Architecture Audit & Defects Found
1. **Nominal multi-subsystem bug in `requirements.py`:** `IntelligenceRequirementAnalyzer` previously checked `len(affected_subsystems) >= 2`, which triggered multi-fault specialists on nominal missions (`["ORBIT", "POWER"]`). Fixed by tracking `faulted_subsystems` separately, reducing nominal dynamic team size from 7 agents (3,850 tokens) to 3 agents (1,700 tokens).
2. **In-memory `OrchestrationStore`:** Orchestration runs were lost on backend restart. Added `OrchestrationRunRow` (`orchestration_runs`) and Alembic migration `d5e6f7a8b9c0` so runs persist durably in SQLAlchemy.
3. **Budget & task-type enforcement:** Added `max_model_calls` runtime enforcement in `MultiAgentOrchestrator`, `supported_task_types` check in `TaskDependencyGraph`, and `validate_capability_coverage` in `team_engine.py`.

## 2. Specialist Reasoning Classification (§7)
All 10 specialists in `SpecialistRunner` (`backend/app/ai/formation/specialists.py`) are **`DETERMINISTIC_TOOL_BACKED`**: they invoke read-only/simulation tools via `AiToolBroker` and apply deterministic rule-based synthesis (0 LLM calls). None are `MODEL_BACKED` or `HYBRID` in the offline baseline.

## 3. Capability Maturity Separation
- **Implemented & Verified:** `ControlledAgentRegistry`, `IntelligenceRequirementAnalyzer`, `DynamicTeamFormationEngine`, `TaskDependencyGraph`, `MultiAgentOrchestrator`, `CriticAgent`, `VerificationAgent`, durable `OrchestrationRunRow` persistence, `Phase5Evaluator`, `/orchestration/*` & `/agents/registry` RBAC APIs.
- **Experimental:** 30-trial benchmark & ablation comparisons (deterministic tool-backed specialists yield zero variance in agent/token counts across trials).
- **Planned (Phase 6+):** LLM-backed specialist variants, constellation coordination, reinforcement/episodic learning.
