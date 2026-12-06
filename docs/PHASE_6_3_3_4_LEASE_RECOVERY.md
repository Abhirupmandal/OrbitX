# ORBIT-X Phase 6.3.3.4 — Reservation Ownership & Recovery

**Module:** [global_governance.py](file:///f:/ORBIT_X/backend/app/ai/routing/global_governance.py)  
**Test Suite:** [test_phase6_3_3_4_lease_recovery.py](file:///f:/ORBIT_X/backend/tests/test_phase6_3_3_4_lease_recovery.py)

---

## 1. Ownership Model

Every `GlobalResourceReservationRow` records:
- `owner_pid` (`os.getpid()`)
- `owner_host` (`socket.gethostname()`)
- `owner_instance_id` (`<host>:<pid>:<ulid>` generated once per process)
- `created_at_epoch`, `expires_at_epoch`, `released_at_epoch`
- `status` (`ACTIVE`, `RELEASED`, `EXPIRED`, `RECOVERED_DEAD_PROCESS`, `FAILED`, `TIMEOUT`)
- `renewal_count` (`0 .. max_lease_renewals=3`)

## 2. Safe Recovery Rules

An `ACTIVE` lease is recovered **only** when:
1. `expires_at_epoch <= now` (`status="EXPIRED"`), **OR**
2. `owner_host == current_host` AND OS liveness check (`is_local_pid_alive(owner_pid)`) confirms the PID is dead (`status="RECOVERED_DEAD_PROCESS"`).

Ambiguous/live PIDs (including PID reuse) are **never** reclaimed early and fail closed until `expires_at_epoch` elapses.

## 3. Real OS Multiprocess Test (`test_real_os_multiprocess_live_lease_not_reclaimed`)

- Spawned OS child Process A (`multiprocessing.get_context("spawn")`) acquires the sole global reservation on a shared SQLite DB.
- Process B runs `recover_stale_leases()` while Process A is still alive: `recovered == 0`, Process B is denied (`granted == False`), and Process A's lease remains `ACTIVE`.
- Process A releases (`"RELEASED"`), returning `active_reservations == 0`.
