"""Phase 6.3.1 Output Reliability & Ollama Constrained Schema Tests."""
from __future__ import annotations

import httpx

from app.ai.model import ChatMessage, FinishReason, InferenceRequest, OllamaModelAdapter


def test_ollama_adapter_passes_response_schema_when_provided(monkeypatch) -> None:
    captured_payloads: list[dict] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "message": {
                    "content": (
                        '{"summary":"Nominal","evidence_refs":["prov:twin:SC-1:v0"],'
                        '"uncertainties":[],"recommendation":"POINT_T1","refusal":false}'
                    )
                },
                "prompt_eval_count": 40,
                "eval_count": 25,
            }

    def _fake_post(self, url, json=None, **kwargs):  # noqa: A002
        captured_payloads.append(json)
        return _FakeResp()

    monkeypatch.setattr(httpx.Client, "post", _fake_post)

    schema = {
        "type": "object",
        "properties": {"summary": {"type": "string"}},
        "required": ["summary"],
        "additionalProperties": False,
    }
    adapter = OllamaModelAdapter(model="qwen2.5:1.5b")

    r_schema = adapter.infer(
        InferenceRequest(messages=[ChatMessage(role="user", content="{}")], response_schema=schema)
    )
    assert r_schema.finish_reason == FinishReason.STOP
    assert captured_payloads[0]["format"] == schema

    r_default = adapter.infer(InferenceRequest(messages=[ChatMessage(role="user", content="{}")]))
    assert r_default.finish_reason == FinishReason.STOP
    assert captured_payloads[1]["format"] == "json"
