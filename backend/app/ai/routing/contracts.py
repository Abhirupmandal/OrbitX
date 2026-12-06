"""Phase 6 Model Registry, Routing, Inference Trace, and Experiment Contracts."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ModelAvailability(str, Enum):
    """Live availability states for registered models (Phase 6 §3)."""

    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNLOADED = "UNLOADED"
    LOADING = "LOADING"
    READY = "READY"
    FAILED = "FAILED"


class RoutingStrategy(str, Enum):
    """Deterministic model routing strategies (Phase 6 §5)."""

    QUALITY_FIRST = "QUALITY_FIRST"
    LATENCY_FIRST = "LATENCY_FIRST"
    RESOURCE_CONSTRAINED = "RESOURCE_CONSTRAINED"
    ENERGY_AWARE = "ENERGY_AWARE"
    DETERMINISTIC_FALLBACK = "DETERMINISTIC_FALLBACK"


class ModelDefinition(BaseModel):
    """Trusted model catalog entry (§3)."""

    model_config = ConfigDict(extra="forbid")

    model_id: str
    model_name: str
    provider: str  # "deterministic_fallback" | "mock" | "ollama" | "llama_cpp"
    architecture: str
    parameter_count: str
    quantization: str  # "NONE" | "FP16" | "INT8" | "INT4" | "Q4_K_M"
    context_window: int = Field(gt=0)
    estimated_vram_mb: int = Field(ge=0)
    estimated_ram_mb: int = Field(ge=0)
    supported_task_types: list[str]
    capabilities: list[str]
    latency_profile: str  # "ULTRA_LOW" | "LOW" | "MEDIUM" | "HIGH"
    availability: ModelAvailability = ModelAvailability.UNAVAILABLE
    license_metadata: str
    local_or_remote: str = "LOCAL"
    version: str = "1.0"
    configuration: dict[str, Any] = Field(default_factory=dict)


class HardwareBudget(BaseModel):
    """Compute & memory constraints enforced by AdaptiveModelRouter (§6)."""

    model_config = ConfigDict(extra="forbid")

    max_vram_mb: int = Field(default=6144, ge=0)
    max_ram_mb: int = Field(default=8192, ge=0)
    max_context_size: int = Field(default=4096, gt=0)
    max_model_calls: int = Field(default=16, gt=0)
    max_inference_time_s: float = Field(default=15.0, gt=0.0)
    max_tokens: int = Field(default=2048, gt=0)
    max_concurrent_requests: int = Field(default=2, gt=0)
    allow_cpu_fallback: bool = True
    allow_remote: bool = False


class RoutingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_role: str
    task_type: str
    task_complexity: str = "STANDARD"
    required_capabilities: list[str] = Field(default_factory=list)
    context_size: int = Field(default=1024, ge=0)
    latency_budget_ms: float = Field(default=5000.0, gt=0.0)
    strategy: RoutingStrategy = RoutingStrategy.RESOURCE_CONSTRAINED
    budget: HardwareBudget = Field(default_factory=HardwareBudget)
    privacy_local_only: bool = True


class RoutingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected_model_id: str | None
    selected_provider: str | None
    fallback_model_id: str
    strategy: RoutingStrategy
    rationale: str
    estimated_vram_mb: int = 0
    estimated_ram_mb: int = 0
    estimated_compute_cost: float = 0.0
    used_cpu_fallback: bool = False
    used_deterministic_fallback: bool = False
    refused: bool = False
    refusal_reason: str | None = None
    routing_trace: list[str] = Field(default_factory=list)


class ModelInferenceTrace(BaseModel):
    """Append-only observability record for one model inference / routing event (§9)."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    orchestration_run_id: str | None = None
    model_id: str
    provider: str
    model_version: str
    agent_id: str
    mission_id: str
    task_type: str
    routing_strategy: RoutingStrategy
    context_size: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    token_source: str = "ESTIMATED"  # "MEASURED" | "ESTIMATED"
    latency_ms: float = Field(ge=0.0)
    measured_memory_mb: float | None = None
    memory_source: str = "ESTIMATED"  # "MEASURED" | "ESTIMATED" | "UNAVAILABLE"
    estimated_compute_cost: float = Field(ge=0.0)
    fallback_used: bool = False
    fallback_reason: str | None = None
    budget_exhaustion_reason: str | None = None
    requested_budget: dict[str, Any] | None = None
    effective_budget: dict[str, Any] | None = None
    budget_before: dict[str, Any] | None = None
    budget_after: dict[str, Any] | None = None
    global_reservation_id: str | None = None
    global_capacity: dict[str, Any] | None = None
    global_reserved_before: dict[str, Any] | None = None
    global_reserved_after: dict[str, Any] | None = None
    global_reservation_outcome: str | None = None
    global_denial_reason: str | None = None
    global_release_outcome: str | None = None
    status: str = "SUCCESS"  # "SUCCESS" | "FALLBACK" | "REFUSED" | "TIMEOUT" | "FAILED"
    termination_outcome: str = "COMPLETED"
    execution_boundary: str = "IN_PROCESS"
    validation_result: str = "VALID"
    failure_reason: str | None = None
    quantization: str = "NONE"
    adapter_version: str | None = None
    timestamp: str
