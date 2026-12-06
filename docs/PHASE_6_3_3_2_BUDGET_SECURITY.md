# ORBIT-X Phase 6.3.3.2 — Hardware Budget Security

**Implementation:** `SERVER_APPROVED_HARDWARE_BUDGET` and `clamp_hardware_budget(...)` in [budget.py](file:///f:/ORBIT_X/backend/app/ai/routing/budget.py)  
**API Enforcement:** `POST /orchestration/run` ([orchestration.py](file:///f:/ORBIT_X/backend/app/api/routers/orchestration.py))  
**Test Suite:** [test_phase6_3_3_2_budget_security.py](file:///f:/ORBIT_X/backend/tests/test_phase6_3_3_2_budget_security.py)

---

## 1. Server-Approved Resource Ceilings

| Resource Limit | Server Ceiling | Enforcement Policy |
| --- | ---: | --- |
| `max_vram_mb` | `6144` | `min(requested, 6144)` |
| `max_ram_mb` | `8192` | `min(requested, 8192)` |
| `max_context_size` | `4096` | `min(requested, 4096)` |
| `max_model_calls` | `16` | `min(requested, 16)` |
| `max_inference_time_s` | `60.0` | `min(requested, 60.0)` (non-finite / `<= 0` rejected HTTP `422`) |
| `max_tokens` | `4096` | `min(requested, 4096)` |
| `max_concurrent_requests` | `2` | `min(requested, 2)` |
| `allow_cpu_fallback` | `True` | `requested and True` |
| `allow_remote` | `False` | `requested and False` (always `False`) |

## 2. Requested vs. Effective Budget Examples

- **Normal ADMIN request:** `max_tokens=1024, max_inference_time_s=10.0, max_concurrent_requests=1` -> `effective_budget` preserves `{1024, 10.0, 1}`.
- **Excessive ADMIN request:** `max_tokens=999999, max_inference_time_s=3600.0, max_concurrent_requests=32, max_vram_mb=999999, allow_remote=True` -> `effective_budget` clamps to `{4096, 60.0, 2, 6144, allow_remote=False}`, and both `requested_budget` and `effective_budget` are persisted in `ModelInferenceTraceRow`.
- **Missing budget (`None`):** `requested_budget=None`, `effective_budget=SERVER_APPROVED_HARDWARE_BUDGET`.
- **Invalid budget (`max_tokens=-5`, `max_inference_time_s=0`):** rejected with HTTP `422`.
