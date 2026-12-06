"""Runtime HardwareBudget enforcement with atomic reservation & release (Phase 6.1 §2)."""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Any

from app.ai.routing.contracts import HardwareBudget

SERVER_APPROVED_HARDWARE_BUDGET = HardwareBudget(
    max_vram_mb=6144,
    max_ram_mb=8192,
    max_context_size=4096,
    max_model_calls=16,
    max_inference_time_s=60.0,
    max_tokens=4096,
    max_concurrent_requests=2,
    allow_cpu_fallback=True,
    allow_remote=False,
)


def clamp_hardware_budget(
    requested: HardwareBudget | None,
    ceiling: HardwareBudget = SERVER_APPROVED_HARDWARE_BUDGET,
) -> tuple[HardwareBudget, dict[str, Any] | None, dict[str, Any]]:
    """Clamp client-requested HardwareBudget against server ceilings (effective = min(req, ceiling))."""
    if requested is None:
        eff = ceiling.model_copy(deep=True)
        return eff, None, eff.model_dump(mode="json")

    if not math.isfinite(requested.max_inference_time_s) or requested.max_inference_time_s <= 0.0:
        raise ValueError("max_inference_time_s must be finite and > 0")

    eff = HardwareBudget(
        max_vram_mb=min(requested.max_vram_mb, ceiling.max_vram_mb),
        max_ram_mb=min(requested.max_ram_mb, ceiling.max_ram_mb),
        max_context_size=min(requested.max_context_size, ceiling.max_context_size),
        max_model_calls=min(requested.max_model_calls, ceiling.max_model_calls),
        max_inference_time_s=min(requested.max_inference_time_s, ceiling.max_inference_time_s),
        max_tokens=min(requested.max_tokens, ceiling.max_tokens),
        max_concurrent_requests=min(requested.max_concurrent_requests, ceiling.max_concurrent_requests),
        allow_cpu_fallback=bool(requested.allow_cpu_fallback and ceiling.allow_cpu_fallback),
        allow_remote=bool(requested.allow_remote and ceiling.allow_remote),
    )
    return eff, requested.model_dump(mode="json"), eff.model_dump(mode="json")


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
