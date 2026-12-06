# ORBIT-X Phase 6.3.3.1 — Live Inference API Audit

**Endpoint:** `POST /orchestration/run` ([orchestration.py](file:///f:/ORBIT_X/backend/app/api/routers/orchestration.py))  
**Test Suite:** [test_phase6_3_3_1_api_live_inference.py](file:///f:/ORBIT_X/backend/tests/test_phase6_3_3_1_api_live_inference.py)

---

## 1. API Accessibility & Authorization Matrix

| Request Condition | Caller Role | HTTP Status | Execution Path & Guarantees |
| --- | --- | ---: | --- |
| Default (`enable_live_local_models=False`) | `OPERATOR` / `ADMIN` | `200` | Deterministic mode; `provider != "ollama"` |
| `enable_live_local_models=True` | `OPERATOR` (or `VIEWER`) | **`403`** | Rejected before orchestration (`ADMIN` required) |
| Extra bypass flag (e.g. `bypass_semantic_validation=True`) | Any | **`422`** | Rejected by `ConfigDict(extra="forbid")` |
| `enable_live_local_models=True` (Ollama offline) | `ADMIN` | `200` | `probe_ollama()` returns `[]`; safe deterministic fallback |
| `enable_live_local_models=True` (Ollama online) | `ADMIN` | `200` | `HardwareBudgetEnforcer` + `BoundedInferenceExecutor` + `validate_minimal_semantic_output` + `ExecutionGate` + HITL + `ModelInferenceTraceRow` DB persistence |

## 2. Limitations

- Live local model inference via `POST /orchestration/run` requires `OperatorRole.ADMIN` and an active local Ollama service (`127.0.0.1:11434`); otherwise it fails closed/safely to deterministic mode.
