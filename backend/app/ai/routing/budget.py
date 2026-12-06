"""Runtime HardwareBudget enforcement with atomic reservation & release (Phase 6.1 §2)."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from app.ai.routing.contracts import HardwareBudget


@dataclass(frozen=True)
class BudgetReservation:
    """Represents one active reservation against a HardwareBudgetEnforcer."""

    reservation_id: str
    reserved_tokens: int
    budget_before: dict[str, Any]
    granted: bool
    exhaustion_reason: str | None = None


@dataclass
class HardwareBudgetEnforcer:
    """Thread-safe per-run enforcer for HardwareBudget limits."""

    budget: HardwareBudget
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _model_calls_used: int = 0
    _tokens_used: int = 0
    _active_concurrent: int = 0
    _counter: int = 0
    _released_ids: set[str] = field(default_factory=set, repr=False)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_unlocked()

    def _snapshot_unlocked(self) -> dict[str, Any]:
        return {
            "model_calls_used": self._model_calls_used,
            "max_model_calls": self.budget.max_model_calls,
            "tokens_used": self._tokens_used,
            "max_tokens": self.budget.max_tokens,
            "active_concurrent": self._active_concurrent,
            "max_concurrent_requests": self.budget.max_concurrent_requests,
            "max_inference_time_s": self.budget.max_inference_time_s,
            "max_vram_mb": self.budget.max_vram_mb,
            "max_ram_mb": self.budget.max_ram_mb,
        }

    def try_reserve(self, *, estimated_tokens: int) -> BudgetReservation:
        """Atomically reserve 1 model call, concurrency slot, and estimated tokens."""
        with self._lock:
            before = self._snapshot_unlocked()
            self._counter += 1
            res_id = f"res-{self._counter}"

            if self._model_calls_used >= self.budget.max_model_calls:
                return BudgetReservation(
                    reservation_id=res_id,
                    reserved_tokens=0,
                    budget_before=before,
                    granted=False,
                    exhaustion_reason=f"max_model_calls={self.budget.max_model_calls} exhausted",
                )
            if self._active_concurrent >= self.budget.max_concurrent_requests:
                return BudgetReservation(
                    reservation_id=res_id,
                    reserved_tokens=0,
                    budget_before=before,
                    granted=False,
                    exhaustion_reason=(
                        f"max_concurrent_requests={self.budget.max_concurrent_requests} reached"
                    ),
                )
            if self._tokens_used + estimated_tokens > self.budget.max_tokens:
                return BudgetReservation(
                    reservation_id=res_id,
                    reserved_tokens=0,
                    budget_before=before,
                    granted=False,
                    exhaustion_reason=(
                        f"max_tokens={self.budget.max_tokens} exhausted "
                        f"(used={self._tokens_used}, requested={estimated_tokens})"
                    ),
                )

            self._model_calls_used += 1
            self._active_concurrent += 1
            self._tokens_used += estimated_tokens
            return BudgetReservation(
                reservation_id=res_id,
                reserved_tokens=estimated_tokens,
                budget_before=before,
                granted=True,
            )

    def release(self, reservation: BudgetReservation, *, actual_tokens: int | None = None) -> dict[str, Any]:
        """Release concurrency slot and reconcile actual provider-reported tokens (idempotent, once)."""
        with self._lock:
            if reservation.granted and reservation.reservation_id not in self._released_ids:
                self._released_ids.add(reservation.reservation_id)
                self._active_concurrent = max(0, self._active_concurrent - 1)
                if actual_tokens is not None:
                    delta = actual_tokens - reservation.reserved_tokens
                    self._tokens_used = max(0, self._tokens_used + delta)
            return self._snapshot_unlocked()
