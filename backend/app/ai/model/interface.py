"""Provider-agnostic, local-first ModelInterface (docs/PHASE_4_ARCHITECTURE.md §6.1)."""
from __future__ import annotations

from enum import Enum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class FinishReason(str, Enum):
    STOP = "STOP"
    LENGTH = "LENGTH"
    TOOL_CALL = "TOOL_CALL"
    ERROR = "ERROR"


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str  # "system" | "user" | "tool"
    content: str
    tool_name: str | None = None


class ModelRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str
    version: str = "1.0"
    quantization: str | None = None


class ModelUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    calls: int = Field(default=1, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)


class ModelCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supports_tool_calls: bool = True
    supports_json_schema: bool = True
    max_context_tokens: int = Field(default=4096, gt=0)
    local_only: bool = True


class ToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class InferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage]
    tools: dict[str, dict[str, Any]] = Field(default_factory=dict)
    response_schema: dict[str, Any] = Field(default_factory=dict)
    max_tokens: int = Field(default=1024, gt=0)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    seed: int | None = 42
    timeout_s: float = Field(default=10.0, gt=0.0)


class InferenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: dict[str, Any] | None = None
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    usage: ModelUsage = Field(default_factory=ModelUsage)
    model_ref: ModelRef
    finish_reason: FinishReason
    raw_error: str | None = None


class ModelInterface(Protocol):
    """The only inference surface AgentRuntime depends on."""

    def capabilities(self) -> ModelCapabilities: ...

    def infer(self, request: InferenceRequest) -> InferenceResponse: ...
