# ORBIT-X Phase 6.3.3.3 — Concurrency & Recovery Evaluation

**Test Suite:** [test_phase6_3_3_3_global_governance.py](file:///f:/ORBIT_X/backend/tests/test_phase6_3_3_3_global_governance.py) (`16` test scenarios)

---

## 1. Verified Concurrency, Accounting & Recovery Properties

1. **Sequential & Concurrent Admission (`1–4`, `14`):** `threading.Barrier(4)` across 4 independent DB-backed `GlobalResourceReservationManager` instances contending for `2` slots (`1400 MB` VRAM each under `3000 MB` ceiling) grants **exactly `2`** and denies `2` with zero oversubscription.
2. **VRAM & RAM Ceilings (`5–6`):** Aggregate VRAM (`3000 MB`) and RAM (`4000 MB`) limits reject any reservation that would exceed remaining global headroom.
3. **Lifecycle & Idempotent Release (`7–11`):** Releases on success (`RELEASED`), failure (`FAILED`), timeout, and cancellation transition `ACTIVE` -> terminal status atomically; duplicate `release()` calls return `ALREADY_RELEASED` without double-decrementing capacity.
4. **TTL Expiration & Crash Recovery (`12–13`):** Leases past `expires_at_epoch` expire automatically on next `try_reserve`/`snapshot`, and `recover_stale_process_leases(current_pid=...)` recovers all `ACTIVE` rows from prior/crashed PIDs (`RECOVERED_ON_RESTART`).
5. **Orchestrator Fallback & Admin Endpoint (`15–16`):** Global capacity denial blocks live model execution (`GLOBAL_CAPACITY_DENIED`), activates deterministic fallback (`fallback_used=True`, `requires_human_approval=True`), and `GET /models/resources` enforces `OperatorRole.ADMIN` (`403` for `OPERATOR`, `200` for `ADMIN`).
