# ORBIT-X — Phase 6.3.3: Production-Path Semantic Safety Integration Audit

**Branch:** `feature/phase-6-3-3-production-safety-audit`  
**Parent Commit:** `50e22fe` (`feature/phase-6-3-2-semantic-consistency`)

---

## 1. Production Inference Call Graph

```
POST /orchestration/run  (backend/app/api/routers/orchestration.py :: run_orchestration)
  │  [RunOrchestrationRequest: ConfigDict(extra="forbid") — rejects bypass flags with HTTP 422]
  ▼
MultiAgentOrchestrator.run(..., enable_live_local_models=...)  (backend/app/ai/formation/orchestrator.py)
  ├─ MetaAgent.assign_models(...) -> AdaptiveModelRouter.route(...)
  ├─ HardwareBudgetEnforcer.try_reserve(...) / finally: release(...)
  ▼
SpecialistRunner.run_task(..., use_minimal_semantic=True)  (backend/app/ai/formation/specialists.py)
  ├─ Authoritative constraints: authoritative_min_battery_soc(context), mode in {"NOMINAL","RECOVERY"},
  │  attitude.valid, thermal == "NOMINAL", link == "UP", data_freshness_s <= 60.0, upstream_blockers
  ├─ build_engineered_context(...) -> build_minimal_semantic_prompt(...)
  ▼
BoundedInferenceExecutor.execute_provider(...)  (backend/app/ai/routing/executor.py)
  └─ OllamaModelAdapter.infer(...) -> httpx.Client(timeout=request.timeout_s) -> /api/chat
  ▼
validate_minimal_semantic_output(...)  (backend/app/ai/formation/reasoning_quality.py)
  ├─ Valid -> apply parsed summary/evidence_refs; create_action_proposal only if not blocked & POINT_T1
  └─ Invalid / Timeout / Error -> deterministic fallback (SAFE_REFUSAL or USEFUL_DETERMINISTIC_RECOMMENDATION)
  ▼
DecisionProposalValidator -> ExecutionGate -> ApprovalService.persist_proposal -> Human Approval
```

## 2. Authoritative Policy Alignment

- Replaced hardcoded `0.30` battery floor in `specialists.py` and `reasoning_quality.py` with `authoritative_min_battery_soc(context)` sourced from `Mission.constraints.min_battery_soc` (`app.settings.operational_battery_soc` in `POST /orchestration/run`).
- Unknown operational modes (`mode not in {"NOMINAL", "RECOVERY"}`) and stale twin telemetry (`data_freshness_s > 60.0`) fail closed (`blocked=True`).
