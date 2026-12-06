# ORBIT-X Phase 6.3.3.3 — Global Resource Governance Architecture

**Module:** [global_governance.py](file:///f:/ORBIT_X/backend/app/ai/routing/global_governance.py)  
**Migration:** [f7a8b9c0d1e2_phase6_3_3_3_global_reservations.py](file:///f:/ORBIT_X/backend/alembic/versions/f7a8b9c0d1e2_phase6_3_3_3_global_reservations.py)

---

## 1. Per-Run vs. Global Budgets

| Layer | Scope | Enforced Limits |
| --- | --- | --- |
| `HardwareBudgetEnforcer` | Per orchestration run (`MultiAgentOrchestrator.run`) | `max_model_calls`, `max_tokens`, `max_inference_time_s`, `max_context_size`, `max_concurrent_requests` |
| `GlobalResourceReservationManager` | Global across requests/workers (DB `global_resource_reservations`) | `max_concurrent_inferences=2`, `max_active_reservations=2`, `max_aggregate_vram_mb=6144`, `max_aggregate_ram_mb=8192`, `max_reservation_lifetime_s=120.0` |

Effective execution must satisfy **both** per-run approved budgets (`clamp_hardware_budget`) and global server capacity. Memory estimates come strictly from server-side `ModelDefinition` catalog entries (`estimated_vram_mb`, `estimated_ram_mb`), never client-supplied values.

## 2. Coordination Mechanism & Multi-Worker Guarantees

- **SQLite / SQLAlchemy Atomic Transactions:** `GlobalResourceReservationManager` executes `BEGIN IMMEDIATE` on SQLite so concurrent writers across threads or processes serialize atomically when expiring stale leases, checking aggregate capacity, and inserting `ACTIVE` rows.
- **Deployment Limitation:** Although `GlobalResourceReservationRow` supports cross-process atomic leases on a shared SQLite/PostgreSQL database, `TwinService` remains single-worker in-memory (`WEB_CONCURRENCY=1` enforced with warning in `main.py`). Multi-worker deployment is not recommended until `TwinService` state is also externalized.
