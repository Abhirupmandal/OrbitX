"""Bounded AgentRuntime: executes reasoning loop with fail-closed fallback (F1–F16)."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

from pydantic import ValidationError

from app.ai.agents.mission_reasoning import MISSION_REASONING_AGENT_ID, MissionReasoningAgent
from app.ai.contracts import (
    AiContext,
    AiPermissionLevel,
    AiRunTrace,
    Assumption,
    ClaimCategory,
    ConstraintCheck,
    DecisionProposal,
    EvidenceRef,
    ExpectedOutcome,
    ProposalSafetyStatus,
    ProposalValidationStatus,
    ProposedActionRef,
    RiskItem,
    ToolCallRef,
    UncertaintyItem,
)
from app.ai.model import (
    ChatMessage,
    DeterministicFallbackModelAdapter,
    FinishReason,
    InferenceRequest,
    ModelInterface,
)
from app.ai.tools import AiToolBroker
from app.domain.spacecraft import SpacecraftState
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid
from app.tools.contracts import ToolContext


@dataclass(frozen=True)
class AgentRunResult:
    """Output of one bounded Mission Reasoning Agent run."""

    proposal: DecisionProposal
    trace: AiRunTrace


class AgentRuntime:
    """Enforces loop bounds, tool allow-listing, provenance checks, and fallback."""

    def __init__(
        self,
        *,
        broker: AiToolBroker,
        model: ModelInterface | None = None,
        fallback_model: ModelInterface | None = None,
        agent: MissionReasoningAgent | None = None,
    ) -> None:
        self._broker = broker
        self._fallback = fallback_model or DeterministicFallbackModelAdapter()
        self._model = model or self._fallback
        self._agent = agent or MissionReasoningAgent()

    def run(
        self,
        *,
        context: AiContext,
        state: SpacecraftState,
        tool_ctx: ToolContext,
    ) -> AgentRunResult:
        """Run the bounded reasoning loop and return an inert DecisionProposal + AiRunTrace."""
        t0 = time.perf_counter()
        constraints = self._agent.constraints
        visible_schemas = self._broker.visible_schemas()
        known_prov_ids = set(context.provenance.ref_ids())

        messages: list[ChatMessage] = [
            ChatMessage(role="system", content=self._agent.system_prompt()),
            ChatMessage(role="user", content=json.dumps(context.model_dump(mode="json"))),
        ]

        tool_calls_log: list[ToolCallRef] = []
        seen_calls: set[tuple[str, str]] = set()
        tokens_in = 0
        tokens_out = 0
        iterations = 0
        fallback_used = False
        failure_code: str | None = None
        active_model: ModelInterface = self._model
        parsed_proposal: DecisionProposal | None = None

        while iterations < constraints.max_iterations:
            elapsed_s = time.perf_counter() - t0
            if elapsed_s > constraints.timeout_s:
                failure_code = "MODEL_CALL_FAILED{timeout}"
                break

            iterations += 1
            resp = active_model.infer(
                InferenceRequest(
                    messages=messages,
                    tools=visible_schemas,
                    response_schema=DecisionProposal.model_json_schema(),
                    max_tokens=constraints.max_tokens,
                    timeout_s=max(0.1, constraints.timeout_s - elapsed_s),
                )
            )
            tokens_in += resp.usage.tokens_in
            tokens_out += resp.usage.tokens_out

            if resp.finish_reason == FinishReason.ERROR:
                failure_code = "MODEL_CALL_FAILED"
                if active_model is not self._fallback:
                    fallback_used = True
                    active_model = self._fallback
                    continue
                break

            if resp.finish_reason == FinishReason.TOOL_CALL and resp.tool_calls:
                for call in resp.tool_calls:
                    if len(tool_calls_log) >= constraints.max_tool_calls:
                        failure_code = "AI_BUDGET_EXCEEDED{tools}"
                        break
                    sig = (call.tool_name, json.dumps(call.arguments, sort_keys=True))
                    if sig in seen_calls:
                        failure_code = "AI_LOOP_DETECTED"
                        break
                    seen_calls.add(sig)

                    obs = self._broker.call(
                        call.tool_name,
                        call.arguments,
                        context=context,
                        state=state,
                        tool_ctx=tool_ctx,
                    )
                    if obs.provenance is not None:
                        known_prov_ids.add(obs.provenance.ref_id)

                    tool_calls_log.append(
                        ToolCallRef(
                            tool_name=call.tool_name,
                            permission_level=obs.permission_level or AiPermissionLevel.READ_ONLY,
                            arguments=call.arguments,
                            succeeded=obs.ok,
                            provenance_ref_id=obs.provenance.ref_id if obs.provenance else None,
                        )
                    )
                    messages.append(
                        ChatMessage(
                            role="tool",
                            tool_name=call.tool_name,
                            content=json.dumps(
                                {
                                    "ok": obs.ok,
                                    "output": obs.output,
                                    "provenance_ref_id": obs.provenance.ref_id if obs.provenance else None,
                                    "error_code": obs.error_code,
                                    "error_message": obs.error_message,
                                }
                            ),
                        )
                    )
                if failure_code in {"AI_BUDGET_EXCEEDED{tools}", "AI_LOOP_DETECTED"}:
                    break
                continue

            if resp.content is not None:
                candidate, err = self._build_and_verify_proposal(
                    raw=resp.content,
                    context=context,
                    known_prov_ids=known_prov_ids,
                    tool_calls_log=tool_calls_log,
                )
                if candidate is not None:
                    parsed_proposal = candidate
                    break
                failure_code = err
                if active_model is not self._fallback:
                    fallback_used = True
                    active_model = self._fallback
                    continue
                break

            failure_code = "AI_OUTPUT_INVALID"
            if active_model is not self._fallback:
                fallback_used = True
                active_model = self._fallback
                continue
            break

        if parsed_proposal is None:
            # Deterministic safe refusal (fail-closed)
            fallback_used = True
            parsed_proposal = self._safe_refusal(
                context=context,
                reason=failure_code or "AI_INSUFFICIENT_EVIDENCE",
                tool_calls_log=tool_calls_log,
            )

        latency_ms = (time.perf_counter() - t0) * 1000.0
        model_ref = getattr(active_model, "_ref", None)
        trace = AiRunTrace(
            run_id=new_ulid(),
            trace_id=context.trace_id,
            context_id=context.context_id,
            agent_id=MISSION_REASONING_AGENT_ID,
            model_provider=model_ref.provider if model_ref else "unknown",
            model_name=model_ref.model if model_ref else "unknown",
            iterations=iterations,
            tool_calls=tool_calls_log,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=round(latency_ms, 3),
            fallback_used=fallback_used,
            failure_code=failure_code,
            proposal_id=parsed_proposal.proposal_id,
            timestamp=utc_now_iso(),
        )
        return AgentRunResult(proposal=parsed_proposal, trace=trace)

    def _build_and_verify_proposal(
        self,
        *,
        raw: dict,
        context: AiContext,
        known_prov_ids: set[str],
        tool_calls_log: list[ToolCallRef],
    ) -> tuple[DecisionProposal | None, str | None]:
        """Validate schema and verify provenance refs (hallucination defense F6)."""
        try:
            evidence = [EvidenceRef.model_validate(e) for e in raw.get("evidence", [])]
            # Verify every cited provenance_ref_id actually exists in AiContext or tool observations
            for ev in evidence:
                if ev.provenance_ref_id not in known_prov_ids:
                    return None, "AI_UNSUPPORTED_CLAIM"

            proposed_actions: list[ProposedActionRef] = []
            for idx, pa in enumerate(raw.get("proposed_actions", [])):
                pa_copy = dict(pa)
                pa_copy.setdefault("proposal_ref_id", f"prop-{idx + 1}")
                pa_copy.setdefault("spacecraft_id", context.spacecraft.spacecraft_id)
                ref = ProposedActionRef.model_validate(pa_copy)
                for eref in ref.evidence_refs:
                    if eref not in known_prov_ids:
                        return None, "AI_UNSUPPORTED_CLAIM"
                proposed_actions.append(ref)

            refusal_reason = raw.get("refusal_reason")
            validation_status = (
                ProposalValidationStatus.INSUFFICIENT_EVIDENCE
                if refusal_reason
                else ProposalValidationStatus.UNTESTED
            )

            proposal = DecisionProposal(
                proposal_id=new_ulid(),
                mission_id=context.mission.mission_id,
                agent_id=MISSION_REASONING_AGENT_ID,
                objective=context.mission.objective,
                situation_summary=str(raw["situation_summary"]),
                situation_category=ClaimCategory.INFERENCE,
                assumptions=[Assumption.model_validate(a) for a in raw.get("assumptions", [])],
                proposed_actions=proposed_actions,
                expected_outcomes=[ExpectedOutcome.model_validate(o) for o in raw.get("expected_outcomes", [])],
                risks=[RiskItem.model_validate(r) for r in raw.get("risks", [])],
                constraints_checked=[ConstraintCheck.model_validate(c) for c in raw.get("constraints_checked", [])],
                tools_used=list(tool_calls_log),
                evidence=evidence,
                confidence=float(raw.get("confidence", 0.0)),
                uncertainty=[UncertaintyItem.model_validate(u) for u in raw.get("uncertainty", [])],
                requires_human_approval=True,
                validation_status=validation_status,
                safety_status=ProposalSafetyStatus.UNCHECKED,
                refusal_reason=refusal_reason,
                timestamp=utc_now_iso(),
            )
            return proposal, None
        except (KeyError, TypeError, ValueError, ValidationError):
            return None, "AI_OUTPUT_SCHEMA_MISMATCH"

    @staticmethod
    def _safe_refusal(
        *,
        context: AiContext,
        reason: str,
        tool_calls_log: list[ToolCallRef],
    ) -> DecisionProposal:
        return DecisionProposal(
            proposal_id=new_ulid(),
            mission_id=context.mission.mission_id,
            agent_id=MISSION_REASONING_AGENT_ID,
            objective=context.mission.objective,
            situation_summary=f"Unable to produce a verified proposal ({reason}); holding in safe state.",
            situation_category=ClaimCategory.INFERENCE,
            proposed_actions=[],
            tools_used=list(tool_calls_log),
            evidence=[],
            confidence=0.0,
            uncertainty=[UncertaintyItem(topic="reasoning_failure", reason=reason, impact="HIGH")],
            requires_human_approval=True,
            validation_status=ProposalValidationStatus.INSUFFICIENT_EVIDENCE,
            safety_status=ProposalSafetyStatus.UNCHECKED,
            refusal_reason=reason,
            timestamp=utc_now_iso(),
        )
