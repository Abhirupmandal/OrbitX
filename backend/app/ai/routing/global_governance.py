"""Cross-request / cross-process GlobalResourceReservationManager (Phase 6.3.3.3–6.3.3.4)."""
from __future__ import annotations

import ctypes
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.platform import orm
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid

HOST_ID: str = socket.gethostname()
PROCESS_INSTANCE_ID: str = f"{HOST_ID}:{os.getpid()}:{new_ulid()}"


def is_local_pid_alive(pid: int) -> bool:
    """Check whether a PID is currently alive on the local host (fail closed on ambiguity)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            err = kernel32.GetLastError()
            # 5 = ERROR_ACCESS_DENIED (alive under higher privilege); 87 = ERROR_INVALID_PARAMETER (dead)
            return err == 5
        try:
            exit_code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True


class GlobalResourceLimits(BaseModel):
    """Server-controlled global active resource ceilings."""

    model_config = ConfigDict(extra="forbid")

    max_concurrent_inferences: int = Field(default=2, gt=0)
    max_active_reservations: int = Field(default=2, gt=0)
    max_aggregate_vram_mb: int = Field(default=6144, ge=0)
    max_aggregate_ram_mb: int = Field(default=8192, ge=0)
    max_reservation_lifetime_s: float = Field(default=120.0, gt=0.0)
    max_lease_renewals: int = Field(default=3, ge=0)


@dataclass(frozen=True)
class GlobalReservationResult:
    """Outcome of one atomic global admission attempt."""

    reservation_id: str
    granted: bool
    outcome: str  # "GRANTED" | "DENIED"
    denial_reason: str | None
    capacity: dict[str, Any]
    reserved_before: dict[str, Any]
    reserved_after: dict[str, Any]
    vram_mb: int
    ram_mb: int
    owner_instance_id: str = PROCESS_INSTANCE_ID
    expired_recovered: int = 0


@dataclass
class _MemLease:
    reservation_id: str
    owner_id: str
    owner_pid: int
    owner_host: str
    owner_instance_id: str
    model_id: str
    provider: str
    vram_mb: int
    ram_mb: int
    status: str
    renewal_count: int
    created_at_epoch: float
    expires_at_epoch: float
    released_at_epoch: float | None = None


@dataclass
class GlobalResourceReservationManager:
    """Atomic global reservation manager with safe ownership, bounded renewal, and fail-closed DB."""

    limits: GlobalResourceLimits = field(default_factory=GlobalResourceLimits)
    session_factory: sessionmaker[Session] | None = None
    instance_id: str = field(default_factory=lambda: PROCESS_INSTANCE_ID)
    host_id: str = field(default_factory=lambda: HOST_ID)
    pid_alive_fn: Callable[[int], bool] = field(default=is_local_pid_alive, repr=False)
    sqlite_busy_timeout_ms: int = 2000
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _mem_leases: dict[str, _MemLease] = field(default_factory=dict, repr=False)

    def _capacity_dict(self) -> dict[str, Any]:
        return self.limits.model_dump(mode="json")

    def _snapshot_from_rows(self, active_rows: list[Any]) -> dict[str, Any]:
        return {
            "active_reservations": len(active_rows),
            "reserved_vram_mb": sum(int(r.vram_mb) for r in active_rows),
            "reserved_ram_mb": sum(int(r.ram_mb) for r in active_rows),
        }

    def _begin_sqlite_immediate(self, session: Session) -> None:
        if session.bind is not None and session.bind.dialect.name == "sqlite":
            session.execute(text(f"PRAGMA busy_timeout = {int(self.sqlite_busy_timeout_ms)}"))
            session.execute(text("BEGIN IMMEDIATE"))

    def _expire_mem_unlocked(self, now: float) -> int:
        expired = 0
        for lease in self._mem_leases.values():
            if lease.status == "ACTIVE" and lease.expires_at_epoch <= now:
                lease.status = "EXPIRED"
                lease.released_at_epoch = now
                expired += 1
        return expired

    def try_reserve(
        self,
        *,
        owner_id: str,
        model_id: str,
        provider: str,
        vram_mb: int,
        ram_mb: int,
        lifetime_s: float | None = None,
        now_epoch: float | None = None,
        owner_pid: int | None = None,
        owner_instance_id: str | None = None,
    ) -> GlobalReservationResult:
        now = float(now_epoch if now_epoch is not None else time.time())
        ttl = min(float(lifetime_s or self.limits.max_reservation_lifetime_s), self.limits.max_reservation_lifetime_s)
        res_id = f"gres-{new_ulid()}"
        pid = int(owner_pid if owner_pid is not None else os.getpid())
        inst_id = owner_instance_id or self.instance_id
        req_vram = max(0, int(vram_mb))
        req_ram = max(0, int(ram_mb))

        if self.session_factory is None:
            with self._lock:
                expired = self._expire_mem_unlocked(now)
                active = [lease for lease in self._mem_leases.values() if lease.status == "ACTIVE"]
                before = self._snapshot_from_rows(active)
                denial = self._check_limits(before, req_vram, req_ram)
                if denial is not None:
                    return GlobalReservationResult(
                        reservation_id=res_id,
                        granted=False,
                        outcome="DENIED",
                        denial_reason=denial,
                        capacity=self._capacity_dict(),
                        reserved_before=before,
                        reserved_after=before,
                        vram_mb=req_vram,
                        ram_mb=req_ram,
                        owner_instance_id=inst_id,
                        expired_recovered=expired,
                    )
                self._mem_leases[res_id] = _MemLease(
                    reservation_id=res_id,
                    owner_id=owner_id,
                    owner_pid=pid,
                    owner_host=self.host_id,
                    owner_instance_id=inst_id,
                    model_id=model_id,
                    provider=provider,
                    vram_mb=req_vram,
                    ram_mb=req_ram,
                    status="ACTIVE",
                    renewal_count=0,
                    created_at_epoch=now,
                    expires_at_epoch=now + ttl,
                )
                after = self._snapshot_from_rows(
                    [lease for lease in self._mem_leases.values() if lease.status == "ACTIVE"]
                )
                return GlobalReservationResult(
                    reservation_id=res_id,
                    granted=True,
                    outcome="GRANTED",
                    denial_reason=None,
                    capacity=self._capacity_dict(),
                    reserved_before=before,
                    reserved_after=after,
                    vram_mb=req_vram,
                    ram_mb=req_ram,
                    owner_instance_id=inst_id,
                    expired_recovered=expired,
                )

        # DB-backed atomic reservation; fails closed on lock/SQLAlchemy errors
        with self._lock:
            try:
                with self.session_factory() as session:
                    self._begin_sqlite_immediate(session)
                    exp_res = session.execute(
                        update(orm.GlobalResourceReservationRow)
                        .where(
                            orm.GlobalResourceReservationRow.status == "ACTIVE",
                            orm.GlobalResourceReservationRow.expires_at_epoch <= now,
                        )
                        .values(status="EXPIRED", released_at_epoch=now)
                    )
                    expired = int(exp_res.rowcount or 0)
                    active_rows = list(
                        session.scalars(
                            select(orm.GlobalResourceReservationRow).where(
                                orm.GlobalResourceReservationRow.status == "ACTIVE"
                            )
                        )
                    )
                    before = self._snapshot_from_rows(active_rows)
                    denial = self._check_limits(before, req_vram, req_ram)
                    if denial is not None:
                        session.commit()
                        return GlobalReservationResult(
                            reservation_id=res_id,
                            granted=False,
                            outcome="DENIED",
                            denial_reason=denial,
                            capacity=self._capacity_dict(),
                            reserved_before=before,
                            reserved_after=before,
                            vram_mb=req_vram,
                            ram_mb=req_ram,
                            owner_instance_id=inst_id,
                            expired_recovered=expired,
                        )

                    session.add(
                        orm.GlobalResourceReservationRow(
                            reservation_id=res_id,
                            owner_id=owner_id,
                            owner_pid=pid,
                            owner_host=self.host_id,
                            owner_instance_id=inst_id,
                            model_id=model_id,
                            provider=provider,
                            vram_mb=req_vram,
                            ram_mb=req_ram,
                            status="ACTIVE",
                            renewal_count=0,
                            created_at_epoch=now,
                            expires_at_epoch=now + ttl,
                            released_at_epoch=None,
                            created_at=utc_now_iso(),
                        )
                    )
                    session.commit()
                    after = {
                        "active_reservations": before["active_reservations"] + 1,
                        "reserved_vram_mb": before["reserved_vram_mb"] + req_vram,
                        "reserved_ram_mb": before["reserved_ram_mb"] + req_ram,
                    }
                    return GlobalReservationResult(
                        reservation_id=res_id,
                        granted=True,
                        outcome="GRANTED",
                        denial_reason=None,
                        capacity=self._capacity_dict(),
                        reserved_before=before,
                        reserved_after=after,
                        vram_mb=req_vram,
                        ram_mb=req_ram,
                        owner_instance_id=inst_id,
                        expired_recovered=expired,
                    )
            except (OperationalError, SQLAlchemyError) as exc:
                empty = {"active_reservations": 0, "reserved_vram_mb": 0, "reserved_ram_mb": 0}
                return GlobalReservationResult(
                    reservation_id=res_id,
                    granted=False,
                    outcome="DENIED",
                    denial_reason=f"global_governance_db_error: {exc}",
                    capacity=self._capacity_dict(),
                    reserved_before=empty,
                    reserved_after=empty,
                    vram_mb=req_vram,
                    ram_mb=req_ram,
                    owner_instance_id=inst_id,
                )

    def _check_limits(self, before: dict[str, Any], req_vram: int, req_ram: int) -> str | None:
        if before["active_reservations"] >= self.limits.max_concurrent_inferences:
            return f"global_max_concurrent_inferences={self.limits.max_concurrent_inferences} reached"
        if before["active_reservations"] >= self.limits.max_active_reservations:
            return f"global_max_active_reservations={self.limits.max_active_reservations} reached"
        if before["reserved_vram_mb"] + req_vram > self.limits.max_aggregate_vram_mb:
            return (
                f"global_max_aggregate_vram_mb={self.limits.max_aggregate_vram_mb} exceeded "
                f"(used={before['reserved_vram_mb']}, requested={req_vram})"
            )
        if before["reserved_ram_mb"] + req_ram > self.limits.max_aggregate_ram_mb:
            return (
                f"global_max_aggregate_ram_mb={self.limits.max_aggregate_ram_mb} exceeded "
                f"(used={before['reserved_ram_mb']}, requested={req_ram})"
            )
        return None

    def renew(
        self,
        reservation_id: str,
        *,
        owner_instance_id: str | None = None,
        extend_s: float | None = None,
        now_epoch: float | None = None,
    ) -> bool:
        """Bounded, ownership-checked lease renewal; never resurrects expired leases."""
        now = float(now_epoch if now_epoch is not None else time.time())
        inst = owner_instance_id or self.instance_id
        ext = min(
            float(extend_s or self.limits.max_reservation_lifetime_s),
            self.limits.max_reservation_lifetime_s,
        )
        if self.session_factory is None:
            with self._lock:
                lease = self._mem_leases.get(reservation_id)
                if (
                    lease is None
                    or lease.status != "ACTIVE"
                    or lease.expires_at_epoch <= now
                    or lease.owner_instance_id != inst
                    or lease.renewal_count >= self.limits.max_lease_renewals
                ):
                    return False
                lease.renewal_count += 1
                lease.expires_at_epoch = now + ext
                return True

        with self._lock:
            try:
                with self.session_factory() as session:
                    self._begin_sqlite_immediate(session)
                    upd = session.execute(
                        update(orm.GlobalResourceReservationRow)
                        .where(
                            orm.GlobalResourceReservationRow.reservation_id == reservation_id,
                            orm.GlobalResourceReservationRow.status == "ACTIVE",
                            orm.GlobalResourceReservationRow.expires_at_epoch > now,
                            orm.GlobalResourceReservationRow.owner_instance_id == inst,
                            orm.GlobalResourceReservationRow.renewal_count < self.limits.max_lease_renewals,
                        )
                        .values(
                            renewal_count=orm.GlobalResourceReservationRow.renewal_count + 1,
                            expires_at_epoch=now + ext,
                        )
                    )
                    session.commit()
                    return (upd.rowcount or 0) > 0
            except (OperationalError, SQLAlchemyError):
                return False

    def release(
        self,
        reservation_id: str,
        *,
        outcome: str = "RELEASED",
        now_epoch: float | None = None,
    ) -> str:
        """Idempotently release an ACTIVE reservation; duplicate releases are safe no-ops."""
        now = float(now_epoch if now_epoch is not None else time.time())
        if self.session_factory is None:
            with self._lock:
                lease = self._mem_leases.get(reservation_id)
                if lease is None:
                    return "NOT_FOUND"
                if lease.status != "ACTIVE":
                    return "ALREADY_RELEASED"
                lease.status = outcome
                lease.released_at_epoch = now
                return outcome

        with self._lock:
            try:
                with self.session_factory() as session:
                    self._begin_sqlite_immediate(session)
                    upd = session.execute(
                        update(orm.GlobalResourceReservationRow)
                        .where(
                            orm.GlobalResourceReservationRow.reservation_id == reservation_id,
                            orm.GlobalResourceReservationRow.status == "ACTIVE",
                        )
                        .values(status=outcome, released_at_epoch=now)
                    )
                    session.commit()
                    if (upd.rowcount or 0) > 0:
                        return outcome
                    row = session.get(orm.GlobalResourceReservationRow, reservation_id)
                    return "NOT_FOUND" if row is None else "ALREADY_RELEASED"
            except (OperationalError, SQLAlchemyError):
                return "DB_ERROR"

    def recover_stale_leases(
        self,
        *,
        now_epoch: float | None = None,
    ) -> int:
        """Safely recover ONLY expired leases or leases whose local PID is confirmed dead."""
        now = float(now_epoch if now_epoch is not None else time.time())
        if self.session_factory is None:
            with self._lock:
                rec = 0
                for lease in self._mem_leases.values():
                    if lease.status != "ACTIVE":
                        continue
                    if lease.expires_at_epoch <= now:
                        lease.status = "EXPIRED"
                        lease.released_at_epoch = now
                        rec += 1
                    elif lease.owner_host == self.host_id and not self.pid_alive_fn(lease.owner_pid):
                        lease.status = "RECOVERED_DEAD_PROCESS"
                        lease.released_at_epoch = now
                        rec += 1
                return rec

        with self._lock:
            try:
                with self.session_factory() as session:
                    self._begin_sqlite_immediate(session)
                    exp_upd = session.execute(
                        update(orm.GlobalResourceReservationRow)
                        .where(
                            orm.GlobalResourceReservationRow.status == "ACTIVE",
                            orm.GlobalResourceReservationRow.expires_at_epoch <= now,
                        )
                        .values(status="EXPIRED", released_at_epoch=now)
                    )
                    rec = int(exp_upd.rowcount or 0)
                    remaining = list(
                        session.scalars(
                            select(orm.GlobalResourceReservationRow).where(
                                orm.GlobalResourceReservationRow.status == "ACTIVE"
                            )
                        )
                    )
                    for row in remaining:
                        if row.owner_host == self.host_id and not self.pid_alive_fn(row.owner_pid):
                            row.status = "RECOVERED_DEAD_PROCESS"
                            row.released_at_epoch = now
                            rec += 1
                    session.commit()
                    return rec
            except (OperationalError, SQLAlchemyError):
                return 0

    def recover_stale_process_leases(
        self,
        *,
        current_pid: int | None = None,
        now_epoch: float | None = None,
    ) -> int:
        """Backward-compatible alias calling safe recover_stale_leases (never reclaims live PIDs)."""
        return self.recover_stale_leases(now_epoch=now_epoch)

    def snapshot(self, *, now_epoch: float | None = None) -> dict[str, Any]:
        now = float(now_epoch if now_epoch is not None else time.time())
        if self.session_factory is None:
            with self._lock:
                self._expire_mem_unlocked(now)
                active = [lease for lease in self._mem_leases.values() if lease.status == "ACTIVE"]
                snap = self._snapshot_from_rows(active)
                return {
                    "store_mode": "IN_MEMORY",
                    "process_id": os.getpid(),
                    "instance_id": self.instance_id,
                    "limits": self._capacity_dict(),
                    **snap,
                }

        with self._lock:
            with self.session_factory() as session:
                active_rows = list(
                    session.scalars(
                        select(orm.GlobalResourceReservationRow).where(
                            orm.GlobalResourceReservationRow.status == "ACTIVE",
                            orm.GlobalResourceReservationRow.expires_at_epoch > now,
                        )
                    )
                )
                snap = self._snapshot_from_rows(active_rows)
                return {
                    "store_mode": "SQLALCHEMY_DB",
                    "process_id": os.getpid(),
                    "instance_id": self.instance_id,
                    "limits": self._capacity_dict(),
                    **snap,
                }
