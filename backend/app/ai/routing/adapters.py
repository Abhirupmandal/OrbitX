"""Phase 6 local/CI model adapters (MockModelProvider + LlamaCppModelAdapter)."""
from __future__ import annotations

import importlib.util
import time
from typing import Any

from app.ai.model import (
    FinishReason,
    InferenceRequest,
    InferenceResponse,
    ModelCapabilities,
    ModelRef,
    ModelUsage,
)


class MockModelProvider:
    """Mandatory offline/CI test provider implementing ModelInterface."""

    def __init__(
        self,
        *,
        model_id: str = "mock-ci-reasoner",
        canned_content: dict[str, Any] | None = None,
        fail_with: str | None = None,
    ) -> None:
        self._ref = ModelRef(provider="mock", model=model_id, version="1.0.0", quantization="NONE")
        self._canned = canned_content
        self._fail_with = fail_with

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            supports_tool_calls=False,
            supports_json_schema=True,
            max_context_tokens=8192,
            local_only=True,
        )

    def infer(self, request: InferenceRequest) -> InferenceResponse:
        t0 = time.perf_counter()
        if self._fail_with is not None:
            return InferenceResponse(
                content=None,
                usage=ModelUsage(calls=1, latency_ms=(time.perf_counter() - t0) * 1000.0),
                model_ref=self._ref,
                finish_reason=FinishReason.ERROR,
                raw_error=self._fail_with,
            )
        content = self._canned or {
            "situation_summary": "Mock provider verified structured response.",
            "assumptions": [],
            "proposed_actions": [],
            "expected_outcomes": [],
            "risks": [],
            "constraints_checked": [],
            "evidence": [],
            "confidence": 0.75,
            "uncertainty": [],
            "refusal_reason": None,
        }
        return InferenceResponse(
            content=content,
            usage=ModelUsage(
                tokens_in=128,
                tokens_out=64,
                calls=1,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            ),
            model_ref=self._ref,
            finish_reason=FinishReason.STOP,
        )


class LlamaCppModelAdapter:
    """Optional llama.cpp local inference adapter; fails closed when unavailable."""

    def __init__(self, *, model_id: str = "llama3.2:3b-q8", quantization: str = "INT8") -> None:
        self._ref = ModelRef(
            provider="llama_cpp", model=model_id, version="local", quantization=quantization
        )
        self._installed = importlib.util.find_spec("llama_cpp") is not None

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            supports_tool_calls=False,
            supports_json_schema=True,
            max_context_tokens=8192,
            local_only=True,
        )

    def infer(self, request: InferenceRequest) -> InferenceResponse:
        t0 = time.perf_counter()
        if not self._installed:
            return InferenceResponse(
                content=None,
                usage=ModelUsage(calls=1, latency_ms=(time.perf_counter() - t0) * 1000.0),
                model_ref=self._ref,
                finish_reason=FinishReason.ERROR,
                raw_error="llama_cpp backend is not installed on this host",
            )
        return InferenceResponse(
            content=None,
            usage=ModelUsage(calls=1, latency_ms=(time.perf_counter() - t0) * 1000.0),
            model_ref=self._ref,
            finish_reason=FinishReason.ERROR,
            raw_error="no local GGUF model path configured",
        )
