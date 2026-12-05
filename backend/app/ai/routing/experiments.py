"""Quantization, LoRA, QLoRA feasibility & Phase 6 Model Evaluation (§10–12, §14)."""
from __future__ import annotations

import importlib.util
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.ai.model import ChatMessage, DeterministicFallbackModelAdapter, FinishReason, InferenceRequest
from app.ai.routing.adapters import MockModelProvider
from app.ai.routing.contracts import (
    HardwareBudget,
    ModelInferenceTrace,
    RoutingRequest,
    RoutingStrategy,
)
from app.ai.routing.registry import ModelRegistry
from app.ai.routing.router import AdaptiveModelRouter
from app.platform.events import utc_now_iso
from app.platform.ids import new_ulid


class QuantizationExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: str
    formats: list[str] = Field(default_factory=lambda: ["FP16", "INT8", "INT4"])
    vram_ceiling_mb: int = 6144


class LoRAExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: str
    base_model_id: str = "qwen2.5:1.5b-q4"
    rank_r: int = 8
    lora_alpha: int = 16
    target_modules: list[str] = Field(default_factory=lambda: ["q_proj", "v_proj"])
    max_seq_length: int = 1024
    learning_rate: float = 2e-4
    epochs: int = 1
    seed: int = 42


class QLoRAExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: str
    base_model_id: str = "qwen2.5:3b-q4"
    bnb_4bit_quant_type: str = "nf4"
    bnb_4bit_compute_dtype: str = "float16"
    rank_r: int = 8
    lora_alpha: int = 16
    vram_required_mb: int = 4800
    seed: int = 42


class TrainingFeasibilityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cuda_available: bool
    transformers_installed: bool
    peft_installed: bool
    bitsandbytes_installed: bool
    lora_feasible: bool
    qlora_feasible: bool
    reasons: list[str] = Field(default_factory=list)


def check_lora_qlora_feasibility(*, vram_mb: int = 6144) -> TrainingFeasibilityReport:
    """Honest host feasibility check for LoRA and QLoRA fine-tuning (§11–12)."""
    cuda_ok = False
    if importlib.util.find_spec("torch") is not None:
        import torch

        cuda_ok = bool(torch.cuda.is_available())
    tf_ok = importlib.util.find_spec("transformers") is not None
    peft_ok = importlib.util.find_spec("peft") is not None
    bnb_ok = importlib.util.find_spec("bitsandbytes") is not None

    reasons: list[str] = []
    if not cuda_ok:
        reasons.append("torch.cuda.is_available() is False (CPU-only PyTorch installed)")
    if not tf_ok:
        reasons.append("transformers package is not installed")
    if not peft_ok:
        reasons.append("peft package is not installed")
    if not bnb_ok:
        reasons.append("bitsandbytes package is not installed")
    if vram_mb < 4096:
        reasons.append(f"VRAM {vram_mb} MB < 4096 MB minimum")

    return TrainingFeasibilityReport(
        cuda_available=cuda_ok,
        transformers_installed=tf_ok,
        peft_installed=peft_ok,
        bitsandbytes_installed=bnb_ok,
        lora_feasible=cuda_ok and tf_ok and peft_ok,
        qlora_feasible=cuda_ok and tf_ok and peft_ok and bnb_ok and vram_mb >= 4800,
        reasons=reasons,
    )


def run_quantization_comparison(
    *,
    registry: ModelRegistry | None = None,
    budget: HardwareBudget | None = None,
) -> list[dict[str, Any]]:
    """Compare FP16, INT8, and INT4 models against HardwareBudget (§10)."""
    reg = registry or ModelRegistry()
    bgt = budget or HardwareBudget(max_vram_mb=6144, max_ram_mb=8192)
    rows: list[dict[str, Any]] = []
    for m in reg.all():
        if m.quantization in {"FP16", "INT8", "INT4"}:
            fits_vram = m.estimated_vram_mb <= bgt.max_vram_mb
            fits_ram = m.estimated_ram_mb <= bgt.max_ram_mb
            rows.append(
                {
                    "model_id": m.model_id,
                    "quantization": m.quantization,
                    "estimated_vram_mb": m.estimated_vram_mb,
                    "estimated_ram_mb": m.estimated_ram_mb,
                    "fits_vram_6gb": fits_vram,
                    "fits_ram_budget": fits_ram,
                    "availability": m.availability.value,
                }
            )
    return rows


class Phase6Evaluator:
    """Evaluates Baselines A–H using AdaptiveModelRouter + ModelInferenceTrace (§14)."""

    def evaluate_all(self, *, mission_id: str = "eval-m1") -> list[ModelInferenceTrace]:
        reg = ModelRegistry()
        router = AdaptiveModelRouter(reg)
        traces: list[ModelInferenceTrace] = []

        cases = [
            ("A_DETERMINISTIC_BASELINE", RoutingStrategy.DETERMINISTIC_FALLBACK, HardwareBudget()),
            ("B_BASE_SMALL_MOCK", RoutingStrategy.RESOURCE_CONSTRAINED, HardwareBudget(max_vram_mb=2048)),
            ("C_BASE_MEDIUM_MOCK", RoutingStrategy.QUALITY_FIRST, HardwareBudget(max_vram_mb=6144)),
            ("D_QUANTIZED_INT4_FALLBACK", RoutingStrategy.ENERGY_AWARE, HardwareBudget(max_vram_mb=1600)),
            ("E_LORA_CONFIGURED_FALLBACK", RoutingStrategy.QUALITY_FIRST, HardwareBudget(max_vram_mb=4096)),
            ("F_QLORA_INFEASIBLE_FALLBACK", RoutingStrategy.RESOURCE_CONSTRAINED, HardwareBudget(max_vram_mb=512)),
            ("G_ADAPTIVE_ROUTING", RoutingStrategy.LATENCY_FIRST, HardwareBudget()),
            ("H_ADAPTIVE_WITH_FALLBACK", RoutingStrategy.RESOURCE_CONSTRAINED, HardwareBudget()),
        ]

        det_adapter = DeterministicFallbackModelAdapter()
        mock_adapter = MockModelProvider()

        for label, strat, bgt in cases:
            dec = router.route(
                RoutingRequest(
                    agent_role="mission_synthesis",
                    task_type="mission_synthesis",
                    strategy=strat,
                    budget=bgt,
                )
            )
            chosen_id = dec.selected_model_id or dec.fallback_model_id
            mdef = reg.get(chosen_id)
            adapter = mock_adapter if (mdef and mdef.provider == "mock") else det_adapter
            resp = adapter.infer(
                InferenceRequest(messages=[ChatMessage(role="user", content="{}")])
            )
            valid = resp.finish_reason != FinishReason.ERROR and resp.content is not None
            traces.append(
                ModelInferenceTrace(
                    trace_id=new_ulid(),
                    model_id=chosen_id,
                    provider=dec.selected_provider or "deterministic_fallback",
                    model_version=mdef.version if mdef else "1.0",
                    agent_id=label,
                    mission_id=mission_id,
                    task_type="mission_synthesis",
                    routing_strategy=strat,
                    context_size=1024,
                    input_tokens=resp.usage.tokens_in,
                    output_tokens=resp.usage.tokens_out,
                    latency_ms=round(resp.usage.latency_ms, 3),
                    estimated_compute_cost=dec.estimated_compute_cost,
                    fallback_used=dec.used_deterministic_fallback,
                    validation_result="VALID" if valid else "INVALID",
                    failure_reason=resp.raw_error,
                    quantization=mdef.quantization if mdef else "NONE",
                    timestamp=utc_now_iso(),
                )
            )
        return traces
