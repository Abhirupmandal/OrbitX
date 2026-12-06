# ORBIT-X — Phase 6.3.3.3: Global Resource Governance & Cross-Request Budget Enforcement

**Branch:** `feature/phase-6-3-3-3-global-resource-governance`  
**Parent Commit:** `8b864cd` (`feature/phase-6-3-3-2-budget-metric-integrity`)

---

## 1. Summary

1. **Global Admission Control (`GlobalResourceReservationManager`):**
   - Implemented in [global_governance.py](file:///f:/ORBIT_X/backend/app/ai/routing/global_governance.py), backed by `global_resource_reservations` ([orm.py](file:///f:/ORBIT_X/backend/app/platform/orm.py), Alembic revision `f7a8b9c0d1e2`).
   - Enforces global limits (`max_concurrent_inferences=2`, `max_active_reservations=2`, `max_aggregate_vram_mb=6144`, `max_aggregate_ram_mb=8192`, `max_reservation_lifetime_s=120.0`) across independent concurrent `POST /orchestration/run` requests.
2. **Lifecycle & Crash Recovery:**
   - Reservations are acquired before live/non-deterministic model inference and released idempotently in `finally:` on success, error, timeout, semantic rejection, cancellation, or exception.
   - Abandoned leases expire automatically (`expires_at_epoch <= now`), and `create_app()` `lifespan` ([main.py](file:///f:/ORBIT_X/backend/app/api/main.py)) calls `recover_stale_process_leases()` on startup.
3. **Observability & Admin Read-Only Endpoint:**
   - Extended `ModelInferenceTrace` ([contracts.py](file:///f:/ORBIT_X/backend/app/ai/routing/contracts.py)) with `global_reservation_id`, `global_capacity`, `global_reserved_before`, `global_reserved_after`, `global_reservation_outcome`, `global_denial_reason`, and `global_release_outcome`.
   - Added read-only `GET /models/resources` ([models.py](file:///f:/ORBIT_X/backend/app/api/routers/models.py)) gated to `OperatorRole.ADMIN`.
