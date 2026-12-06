# ORBIT-X — Phase 6.3.3.4: Reservation Lease Recovery & Cross-Process Coordination Audit

**Branch:** `feature/phase-6-3-3-4-lease-recovery-audit`  
**Parent Commit:** `6ed33ba` (`feature/phase-6-3-3-3-global-resource-governance`)

---

## 1. Audit Findings & Fixes

1. **Unsafe PID-Inequality Recovery Fixed:**
   - Phase 6.3.3.3's `recover_stale_process_leases` reclaimed `ACTIVE` leases whenever `owner_pid != current_pid`, which could reclaim a live concurrent process's lease and was vulnerable to OS PID reuse.
   - Phase 6.3.3.4 added `owner_host`, `owner_instance_id` (`<hostname>:<pid>:<ulid>`), and `renewal_count` to `GlobalResourceReservationRow` ([orm.py](file:///f:/ORBIT_X/backend/app/platform/orm.py), Alembic `a8b9c0d1e2f3`) and replaced PID-inequality recovery with `recover_stale_leases(...)` ([global_governance.py](file:///f:/ORBIT_X/backend/app/ai/routing/global_governance.py)).
2. **Bounded Lease Renewal (`renew`):**
   - Ownership-checked (`owner_instance_id == row.owner_instance_id`), bounded to `max_lease_renewals=3`, and cannot resurrect expired leases (`expires_at_epoch <= now`).
3. **Fail-Closed SQLite Transactions:**
   - Configures `PRAGMA busy_timeout = 2000` + `BEGIN IMMEDIATE`; catches `OperationalError` / `SQLAlchemyError` and fails closed (`granted=False`, `global_governance_db_error`).
