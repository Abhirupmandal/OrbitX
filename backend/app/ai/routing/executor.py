"""Bounded inference execution & process-isolated timeout enforcement (Phase 6.1.1)."""
from __future__ import annotations

import multiprocessing
import queue
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Callable

from app.ai.model import FinishReason, InferenceRequest, InferenceResponse, ModelRef, ModelUsage


@dataclass(frozen=True)
class ProviderTimeoutCapability:
    """Declares whether a provider supports native request timeouts and mid-flight cancellation."""

    provider: str
    supports_native_timeout: bool
    supports_midflight_cancellation: bool
    recommended_boundary: str  # "NATIVE_TIMEOUT" | "PROCESS_ISOLATED" | "IN_PROCESS"
    notes: str


PROVIDER_CAPABILITIES: dict[str, ProviderTimeoutCapability] = {
    "deterministic_fallback": ProviderTimeoutCapability(
        provider="deterministic_fallback",
        supports_native_timeout=False,
        supports_midflight_cancellation=False,
        recommended_boundary="IN_PROCESS",
        notes="Synchronous pure-Python deterministic reasoner (<1ms, no network/FFI).",
    ),
    "ollama": ProviderTimeoutCapability(
        provider="ollama",
        supports_native_timeout=True,
        supports_midflight_cancellation=False,
        recommended_boundary="NATIVE_TIMEOUT",
        notes="Uses httpx.Client(timeout=request.timeout_s); socket closes on timeout, no HTTP cancel RPC.",
    ),
    "mock": ProviderTimeoutCapability(
        provider="mock",
        supports_native_timeout=False,
        supports_midflight_cancellation=False,
        recommended_boundary="PROCESS_ISOLATED",
        notes="In-memory test provider; requires process isolation if configured to block/hang.",
    ),
    "llama_cpp": ProviderTimeoutCapability(
        provider="llama_cpp",
        supports_native_timeout=False,
        supports_midflight_cancellation=False,
        recommended_boundary="PROCESS_ISOLATED",
        notes="C/C++ FFI inference cannot be interrupted in-thread; requires process isolation.",
    ),
}


@dataclass(frozen=True)
class BoundedExecutionResult:
    """Outcome of one bounded provider or isolated worker invocation."""

    succeeded: bool
    timed_out: bool
    terminated: bool
    execution_boundary: str
    termination_outcome: str
    elapsed_ms: float
    response: InferenceResponse | None = None
    result: Any = None
    error: str | None = None


def _isolated_worker_entry(
    fn: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    out_q: Any,
) -> None:
    """Top-level spawn-safe worker entrypoint."""
    try:
        res = fn(*args, **kwargs)
        out_q.put(("OK", res))
    except Exception as exc:  # noqa: BLE001
        out_q.put(("ERR", f"{type(exc).__name__}: {exc}"))


def run_in_isolated_process(
    fn: Callable[..., Any],
    *args: Any,
    timeout_s: float,
    **kwargs: Any,
) -> BoundedExecutionResult:
    """Execute a picklable callable in a spawned child process and hard-terminate on timeout."""
    t0 = time.perf_counter()
    ctx = multiprocessing.get_context("spawn")
    out_q = ctx.Queue(maxsize=1)
    proc = ctx.Process(target=_isolated_worker_entry, args=(fn, args, kwargs, out_q), daemon=True)
    proc.start()
    proc.join(timeout=max(0.01, timeout_s))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=0.3)
        outcome = "PROCESS_TERMINATED"
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=0.3)
            outcome = "PROCESS_KILLED"
        return BoundedExecutionResult(
            succeeded=False,
            timed_out=True,
            terminated=True,
            execution_boundary="PROCESS_ISOLATED",
            termination_outcome=outcome,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            error=f"isolated worker exceeded timeout_s={timeout_s}",
        )

    try:
        status, payload = out_q.get(timeout=0.2)
    except queue.Empty:
        return BoundedExecutionResult(
            succeeded=False,
            timed_out=False,
            terminated=False,
            execution_boundary="PROCESS_ISOLATED",
            termination_outcome="PROCESS_EXITED_NO_RESULT",
            elapsed_ms=elapsed_ms,
            error=f"isolated worker exited with code {proc.exitcode} without result",
        )
    finally:
        out_q.close()
        out_q.join_thread()

    if status == "OK":
        return BoundedExecutionResult(
            succeeded=True,
            timed_out=False,
            terminated=False,
            execution_boundary="PROCESS_ISOLATED",
            termination_outcome="COMPLETED",
            elapsed_ms=elapsed_ms,
            result=payload,
        )
    return BoundedExecutionResult(
        succeeded=False,
        timed_out=False,
        terminated=False,
        execution_boundary="PROCESS_ISOLATED",
        termination_outcome="FAILED",
        elapsed_ms=elapsed_ms,
        error=str(payload),
    )


def _infer_adapter_in_process(adapter: Any, request_data: dict[str, Any]) -> dict[str, Any]:
    req = InferenceRequest.model_validate(request_data)
    resp: InferenceResponse = adapter.infer(req)
    return resp.model_dump(mode="json")


def probe_gpu_memory_mb() -> tuple[float | None, str]:
    """Query host GPU VRAM usage via nvidia-smi without fabricating values."""
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first_line = proc.stdout.strip().splitlines()[0].strip()
            return float(first_line), "MEASURED"
    except Exception:  # noqa: BLE001
        pass
    return None, "UNAVAILABLE"


class BoundedInferenceExecutor:
    """Executes provider inference with native timeout or process isolation."""

    def capability_for(self, provider: str) -> ProviderTimeoutCapability:
        return PROVIDER_CAPABILITIES.get(
            provider,
            ProviderTimeoutCapability(
                provider=provider,
                supports_native_timeout=False,
                supports_midflight_cancellation=False,
                recommended_boundary="PROCESS_ISOLATED",
                notes="Unknown provider; requires process isolation for bounded termination.",
            ),
        )

    def execute_provider(
        self,
        *,
        provider: str,
        adapter: Any,
        request: InferenceRequest,
        force_process_isolation: bool = False,
    ) -> BoundedExecutionResult:
        cap = self.capability_for(provider)
        use_isolation = force_process_isolation or cap.recommended_boundary == "PROCESS_ISOLATED"

        if not use_isolation:
            t0 = time.perf_counter()
            try:
                resp: InferenceResponse = adapter.infer(request)
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                is_timeout = resp.finish_reason == FinishReason.ERROR and (
                    "timeout" in (resp.raw_error or "").lower()
                    or "timed out" in (resp.raw_error or "").lower()
                )
                boundary = "NATIVE_TIMEOUT" if cap.supports_native_timeout else "IN_PROCESS"
                outcome = "NATIVE_TIMEOUT" if is_timeout else (
                    "COMPLETED" if resp.finish_reason != FinishReason.ERROR else "FAILED"
                )
                return BoundedExecutionResult(
                    succeeded=resp.finish_reason != FinishReason.ERROR,
                    timed_out=is_timeout,
                    terminated=False,
                    execution_boundary=boundary,
                    termination_outcome=outcome,
                    elapsed_ms=elapsed_ms,
                    response=resp,
                    error=resp.raw_error,
                )
            except Exception as exc:  # noqa: BLE001
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                return BoundedExecutionResult(
                    succeeded=False,
                    timed_out=False,
                    terminated=False,
                    execution_boundary="NATIVE_TIMEOUT" if cap.supports_native_timeout else "IN_PROCESS",
                    termination_outcome="FAILED",
                    elapsed_ms=elapsed_ms,
                    response=InferenceResponse(
                        content=None,
                        usage=ModelUsage(calls=1, latency_ms=elapsed_ms),
                        model_ref=ModelRef(provider=provider, model="unknown"),
                        finish_reason=FinishReason.ERROR,
                        raw_error=str(exc),
                    ),
                    error=str(exc),
                )

        iso = run_in_isolated_process(
            _infer_adapter_in_process,
            adapter,
            request.model_dump(mode="json"),
            timeout_s=request.timeout_s,
        )
        if iso.succeeded and isinstance(iso.result, dict):
            resp = InferenceResponse.model_validate(iso.result)
            is_err = resp.finish_reason == FinishReason.ERROR
            return BoundedExecutionResult(
                succeeded=not is_err,
                timed_out=False,
                terminated=False,
                execution_boundary="PROCESS_ISOLATED",
                termination_outcome="COMPLETED" if not is_err else "FAILED",
                elapsed_ms=iso.elapsed_ms,
                response=resp,
                error=resp.raw_error,
            )
        return BoundedExecutionResult(
            succeeded=False,
            timed_out=iso.timed_out,
            terminated=iso.terminated,
            execution_boundary=iso.execution_boundary,
            termination_outcome=iso.termination_outcome,
            elapsed_ms=iso.elapsed_ms,
            response=InferenceResponse(
                content=None,
                usage=ModelUsage(calls=1, latency_ms=iso.elapsed_ms),
                model_ref=ModelRef(provider=provider, model="isolated"),
                finish_reason=FinishReason.ERROR,
                raw_error=iso.error,
            ),
            error=iso.error,
        )
