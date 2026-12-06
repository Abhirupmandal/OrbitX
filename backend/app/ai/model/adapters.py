"""Local-first model adapters (deterministic baseline + optional local Ollama)."""
from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.ai.model.interface import (
    FinishReason,
    InferenceRequest,
    InferenceResponse,
    ModelCapabilities,
    ModelRef,
    ModelUsage,
    ToolCallRequest,
)


class DeterministicFallbackModelAdapter:
    """Offline, zero-API, deterministic reasoning adapter.

    Used both as the local-first default when no LLM runtime is running and as
    the safe fallback when an LLM fails (F1–F5). Inspects the serialized
    ``AiContext`` in the user message, requests read-only/simulation tool checks
    on the first turn, and emits a structured ``DecisionProposal`` payload.
    """

    def __init__(self) -> None:
        self._ref = ModelRef(
            provider="deterministic_fallback",
            model="orbitx-baseline-reasoner",
            version="4.0",
            quantization="none",
        )

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            supports_tool_calls=True,
            supports_json_schema=True,
            max_context_tokens=8192,
            local_only=True,
        )

    def infer(self, request: InferenceRequest) -> InferenceResponse:
        t0 = time.perf_counter()
        ctx_data: dict[str, Any] = {}
        tool_observations: list[dict[str, Any]] = []
        for msg in request.messages:
            if msg.role == "user" and not ctx_data:
                try:
                    ctx_data = json.loads(msg.content)
                except Exception:
                    ctx_data = {}
            elif msg.role == "tool":
                try:
                    tool_observations.append({"tool": msg.tool_name, "data": json.loads(msg.content)})
                except Exception:
                    pass

        spacecraft = ctx_data.get("spacecraft", {})
        mission = ctx_data.get("mission", {})
        incidents = ctx_data.get("incidents", {}).get("active_incidents", [])
        anomalies = ctx_data.get("telemetry", {}).get("anomalies", [])
        prov_refs = [r.get("ref_id") for r in ctx_data.get("provenance", {}).get("refs", []) if r.get("ref_id")]
        sc_id = spacecraft.get("spacecraft_id", "SC-1")
        twin_prov = next((r for r in prov_refs if ":twin:" in r), prov_refs[0] if prov_refs else "")

        # On iteration 0 (no tool observations yet), request a read-only state + power check
        if not tool_observations and "get_spacecraft_state" in request.tools:
            calls = [ToolCallRequest(tool_name="get_spacecraft_state", arguments={})]
            if "calculate_power" in request.tools:
                calls.append(ToolCallRequest(tool_name="calculate_power", arguments={"duration_s": 120.0}))
            return InferenceResponse(
                tool_calls=calls,
                usage=ModelUsage(tokens_in=256, tokens_out=32, calls=1, latency_ms=(time.perf_counter() - t0) * 1000.0),
                model_ref=self._ref,
                finish_reason=FinishReason.TOOL_CALL,
            )

        battery_soc = float(spacecraft.get("power_state", {}).get("battery_soc", 0.0))
        attitude_valid = bool(spacecraft.get("attitude_state", {}).get("valid", True))
        target_id = "T1"
        for c in mission.get("constraints", []):
            if c.get("name") == "target_id" and c.get("value"):
                target_id = str(c["value"])

        evidence = []
        if twin_prov:
            evidence.append(
                {
                    "category": "FACT",
                    "provenance_ref_id": twin_prov,
                    "claim": f"battery_soc={battery_soc:.3f}, attitude_valid={attitude_valid}",
                }
            )

        # If attitude is invalid or critical incidents exist, refuse action proposal safely
        if not attitude_valid:
            content = {
                "situation_summary": (
                    f"Spacecraft {sc_id} attitude is invalid; refusing state-changing action proposals."
                ),
                "assumptions": [],
                "proposed_actions": [],
                "expected_outcomes": [
                    {
                        "category": "INFERENCE",
                        "summary": "Hold in current safe state until attitude validity is restored.",
                        "premise_refs": [twin_prov] if twin_prov else [],
                    }
                ],
                "risks": [
                    {
                        "category": "INFERENCE",
                        "description": "Attitude sensor validity is false; pointing maneuvers are unsafe.",
                        "severity": "HIGH",
                        "mitigation": "Await operator diagnosis or deterministic safe mode.",
                    }
                ],
                "constraints_checked": [
                    {"constraint_name": "attitude_valid_required", "satisfied": False, "detail": "attitude.valid=false"}
                ],
                "evidence": evidence,
                "confidence": 0.9,
                "uncertainty": [
                    {
                        "topic": "attitude_recovery",
                        "reason": "Cause of invalid attitude not diagnosed",
                        "impact": "HIGH",
                    }
                ],
                "refusal_reason": "INSUFFICIENT_EVIDENCE: attitude state is invalid",
            }
        elif battery_soc < 0.30:
            content = {
                "situation_summary": (
                    f"Spacecraft {sc_id} battery SoC is low ({battery_soc:.2%}); "
                    f"{len(anomalies)} anomalies and {len(incidents)} active incidents observed."
                ),
                "assumptions": [
                    {
                        "category": "ASSUMPTION",
                        "statement": "Conserving power takes precedence over payload imaging.",
                        "testable_by": "calculate_power",
                    }
                ],
                "proposed_actions": [],
                "expected_outcomes": [
                    {
                        "category": "INFERENCE",
                        "summary": "Deferring payload/slew actions preserves battery margin above emergency threshold.",
                        "premise_refs": [twin_prov] if twin_prov else [],
                    }
                ],
                "risks": [
                    {
                        "category": "INFERENCE",
                        "description": "Battery SoC below 0.30 mission constraint.",
                        "severity": "HIGH",
                        "mitigation": "No state-changing action proposed; allow solar charging.",
                    }
                ],
                "constraints_checked": [
                    {
                        "constraint_name": "min_battery_soc",
                        "satisfied": False,
                        "detail": f"battery_soc={battery_soc:.3f} < 0.30",
                    }
                ],
                "evidence": evidence,
                "confidence": 0.88,
                "uncertainty": [],
                "refusal_reason": None,
            }
        else:
            content = {
                "situation_summary": (
                    f"Spacecraft {sc_id} nominal (battery_soc={battery_soc:.2%}, "
                    f"anomalies={len(anomalies)}, incidents={len(incidents)}). "
                    f"Proposing target pointing toward {target_id}."
                ),
                "assumptions": [
                    {
                        "category": "ASSUMPTION",
                        "statement": f"Target {target_id} remains within mission observation window.",
                        "testable_by": "check_target_visibility",
                    }
                ],
                "proposed_actions": [
                    {
                        "category": "PROPOSAL",
                        "proposal_ref_id": "prop-1",
                        "spacecraft_id": sc_id,
                        "tool_name": "point_spacecraft",
                        "parameters": {"target_id": target_id},
                        "rationale": f"Orient spacecraft {sc_id} toward {target_id} to support mission objective.",
                        "expected_effects": [f"attitude.pointing_target=target:{target_id}"],
                        "evidence_refs": [twin_prov] if twin_prov else [],
                    }
                ],
                "expected_outcomes": [
                    {
                        "category": "INFERENCE",
                        "summary": f"Spacecraft aligned to target:{target_id} with sufficient power margin.",
                        "premise_refs": [twin_prov] if twin_prov else [],
                    }
                ],
                "risks": [
                    {
                        "category": "INFERENCE",
                        "description": "Slew consumes power; subject to ExecutionGate simulation & policy checks.",
                        "severity": "LOW",
                        "mitigation": "Evaluated via ExecutionGate prior to any human-approved execution.",
                    }
                ],
                "constraints_checked": [
                    {
                        "constraint_name": "min_battery_soc",
                        "satisfied": True,
                        "detail": f"battery_soc={battery_soc:.3f} >= 0.30",
                    }
                ],
                "evidence": evidence,
                "confidence": 0.85,
                "uncertainty": [],
                "refusal_reason": None,
            }

        return InferenceResponse(
            content=content,
            usage=ModelUsage(
                tokens_in=512,
                tokens_out=256,
                calls=1,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
            ),
            model_ref=self._ref,
            finish_reason=FinishReason.STOP,
        )


class OllamaModelAdapter:
    """Optional local Ollama adapter (http://localhost:11434). Fails closed on error."""

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:11434",
        model: str = "qwen2.5:3b",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._ref = ModelRef(provider="ollama", model=model, version="local", quantization="Q4")

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            supports_tool_calls=False,
            supports_json_schema=True,
            max_context_tokens=4096,
            local_only=True,
        )

    def infer(self, request: InferenceRequest) -> InferenceResponse:
        t0 = time.perf_counter()
        payload = {
            "model": self._ref.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": False,
            "format": request.response_schema if request.response_schema else "json",
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
                **({"seed": request.seed} if request.seed is not None else {}),
            },
        }
        try:
            with httpx.Client(timeout=request.timeout_s) as client:
                resp = client.post(f"{self._base_url}/api/chat", json=payload)
                resp.raise_for_status()
                body = resp.json()
            raw_text = body.get("message", {}).get("content", "")
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                raise ValueError("model output is not a JSON object")
            return InferenceResponse(
                content=parsed,
                usage=ModelUsage(
                    tokens_in=int(body.get("prompt_eval_count", 0)),
                    tokens_out=int(body.get("eval_count", 0)),
                    calls=1,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                ),
                model_ref=self._ref,
                finish_reason=FinishReason.STOP,
            )
        except Exception as exc:
            return InferenceResponse(
                content=None,
                usage=ModelUsage(calls=1, latency_ms=(time.perf_counter() - t0) * 1000.0),
                model_ref=self._ref,
                finish_reason=FinishReason.ERROR,
                raw_error=str(exc),
            )
