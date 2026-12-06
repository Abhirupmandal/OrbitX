"""Reproducible single-invocation verification of real local Ollama qwen2.5:1.5b inference."""
from __future__ import annotations

import json

from app.ai.model import ChatMessage, InferenceRequest, OllamaModelAdapter
from app.ai.routing import (
    BoundedInferenceExecutor,
    HardwareBudget,
    HardwareBudgetEnforcer,
    ModelInferenceTrace,
    ModelRegistry,
    RoutingStrategy,
)
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid


def main() -> None:
    reg = ModelRegistry()
    statuses = reg.probe_ollama()
    print("Registry probe_ollama:", statuses)

    enforcer = HardwareBudgetEnforcer(
        HardwareBudget(max_model_calls=4, max_tokens=2048, max_inference_time_s=30.0)
    )
    resv = enforcer.try_reserve(estimated_tokens=512)
    adapter = OllamaModelAdapter(model="qwen2.5:1.5b")
    executor = BoundedInferenceExecutor()
    user_payload = json.dumps(
        {
            "spacecraft_id": "SC-1",
            "battery_soc": 0.85,
            "attitude_valid": True,
            "thermal": "NOMINAL",
            "link": "UP",
            "provenance": ["prov:twin:SC-1:v1"],
        }
    )
    req = InferenceRequest(
        messages=[
            ChatMessage(
                role="system",
                content=(
                    "Return ONLY valid JSON with keys: "
                    "situation_summary, confidence, refusal_reason, evidence_refs."
                ),
            ),
            ChatMessage(role="user", content=user_payload),
        ],
        max_tokens=192,
        temperature=0.0,
        seed=42,
        timeout_s=90.0,
    )
    res = executor.execute_provider(provider="ollama", adapter=adapter, request=req)
    tok_in = res.response.usage.tokens_in if res.response else 0
    tok_out = res.response.usage.tokens_out if res.response else 0
    after = enforcer.release(resv, actual_tokens=tok_in + tok_out)
    trace = ModelInferenceTrace(
        trace_id=new_ulid(),
        model_id="qwen2.5:1.5b-q4",
        provider="ollama",
        model_version="65ec06548149",
        agent_id="agent.mission_reasoning",
        mission_id="preflight-verify",
        task_type="mission_synthesis",
        routing_strategy=RoutingStrategy.RESOURCE_CONSTRAINED,
        context_size=4096,
        input_tokens=tok_in,
        output_tokens=tok_out,
        token_source="MEASURED",
        latency_ms=res.elapsed_ms,
        measured_memory_mb=None,
        memory_source="UNAVAILABLE",
        estimated_compute_cost=1.9,
        fallback_used=not res.succeeded,
        budget_before=resv.budget_before,
        budget_after=after,
        status="SUCCESS" if res.succeeded else "FAILED",
        termination_outcome=res.termination_outcome,
        execution_boundary=res.execution_boundary,
        validation_result=(
            "VALID"
            if (res.succeeded and res.response and isinstance(res.response.content, dict))
            else "INVALID"
        ),
        failure_reason=res.error,
        quantization="Q4_K_M",
        timestamp=utc_now_iso(),
    )
    print("TRACE:", json.dumps(trace.model_dump(mode="json"), indent=2))
    print("OUTPUT:", json.dumps(res.response.content if res.response else None, indent=2))


if __name__ == "__main__":
    main()
