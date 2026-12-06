# ORBIT-X Phase 6.3.3.4 — Deployment Capability Matrix

| Topology | Supported? | Evidence & Constraints |
| --- | --- | --- |
| **Single-process (`WEB_CONCURRENCY=1`)** | **YES** | Full support (`TwinService` + `GlobalResourceReservationManager`) |
| **Multiple OS processes sharing one local SQLite DB (for resource leases)** | **YES** (for reservations only) | Demonstrated by `test_real_os_multiprocess_live_lease_not_reclaimed` (`BEGIN IMMEDIATE` + `busy_timeout=2000`) |
| **Multiple full API workers (`WEB_CONCURRENCY > 1`)** | **NO** | `TwinService` remains process-local in-memory (`WEB_CONCURRENCY=1` preserved in `main.py`) |
| **Multiple machines / cross-host** | **NO** | SQLite local-file locking does not coordinate across hosts |
