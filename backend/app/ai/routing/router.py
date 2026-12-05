"""Compute-aware, explainable AdaptiveModelRouter (Phase 6 §5–6)."""
from __future__ import annotations

from app.ai.routing.contracts import (
    ModelAvailability,
    ModelDefinition,
    RoutingDecision,
    RoutingRequest,
    RoutingStrategy,
)
from app.ai.routing.registry import ModelRegistry

_LATENCY_RANK = {"ULTRA_LOW": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
_FALLBACK_ID = "orbitx-deterministic-baseline"


class AdaptiveModelRouter:
    """Deterministic, resource-aware model router. Never allows LLM self-routing."""

    def __init__(self, registry: ModelRegistry | None = None) -> None:
        self._registry = registry or ModelRegistry()

    def route(self, req: RoutingRequest) -> RoutingDecision:
        trace: list[str] = [
            f"strategy={req.strategy.value}",
            f"task={req.task_type}",
            f"vram_limit={req.budget.max_vram_mb}MB",
            f"ram_limit={req.budget.max_ram_mb}MB",
        ]

        if req.strategy == RoutingStrategy.DETERMINISTIC_FALLBACK:
            return self._deterministic_decision(req, trace, "Explicit DETERMINISTIC_FALLBACK strategy.")

        candidates: list[ModelDefinition] = []
        for m in self._registry.all():
            if m.availability not in {ModelAvailability.READY, ModelAvailability.AVAILABLE}:
                trace.append(f"skip {m.model_id}: availability={m.availability.value}")
                continue
            if req.privacy_local_only and m.local_or_remote != "LOCAL":
                trace.append(f"skip {m.model_id}: remote_disallowed")
                continue
            if m.context_window < req.context_size or req.context_size > req.budget.max_context_size:
                trace.append(f"skip {m.model_id}: context_window={m.context_window} < {req.context_size}")
                continue
            if req.task_type not in m.supported_task_types:
                trace.append(f"skip {m.model_id}: unsupported_task={req.task_type}")
                continue
            if req.required_capabilities and not set(req.required_capabilities).issubset(set(m.capabilities)):
                trace.append(f"skip {m.model_id}: missing_capabilities")
                continue
            # Check memory fit (VRAM or CPU RAM fallback)
            fits_vram = m.estimated_vram_mb <= req.budget.max_vram_mb
            fits_ram = m.estimated_ram_mb <= req.budget.max_ram_mb
            if not (fits_vram and fits_ram):
                if req.budget.allow_cpu_fallback and fits_ram and m.estimated_vram_mb == 0:
                    pass
                else:
                    trace.append(
                        f"skip {m.model_id}: exceeds memory (vram={m.estimated_vram_mb}, ram={m.estimated_ram_mb})"
                    )
                    continue
            candidates.append(m)

        if not candidates:
            return self._deterministic_decision(
                req, trace, "No model candidates fit availability/budget; falling back to deterministic."
            )

        # Deterministic ranking per strategy
        if req.strategy == RoutingStrategy.QUALITY_FIRST:
            candidates.sort(
                key=lambda m: (
                    0 if m.provider != "deterministic_fallback" else 1,
                    -m.estimated_vram_mb,
                    m.model_id,
                )
            )
        elif req.strategy == RoutingStrategy.LATENCY_FIRST:
            candidates.sort(
                key=lambda m: (_LATENCY_RANK.get(m.latency_profile, 9), m.estimated_vram_mb, m.model_id)
            )
        elif req.strategy in {RoutingStrategy.RESOURCE_CONSTRAINED, RoutingStrategy.ENERGY_AWARE}:
            candidates.sort(
                key=lambda m: (m.estimated_vram_mb, m.estimated_ram_mb, m.model_id)
            )

        chosen = candidates[0]
        used_det = chosen.provider == "deterministic_fallback"
        used_cpu = chosen.estimated_vram_mb == 0 and chosen.provider != "deterministic_fallback"
        cost = round(0.5 + (chosen.estimated_vram_mb / 1000.0), 3)
        trace.append(f"selected={chosen.model_id}")

        return RoutingDecision(
            selected_model_id=chosen.model_id,
            selected_provider=chosen.provider,
            fallback_model_id=_FALLBACK_ID,
            strategy=req.strategy,
            rationale=f"Selected {chosen.model_id} ({chosen.quantization}) under {req.strategy.value}.",
            estimated_vram_mb=chosen.estimated_vram_mb,
            estimated_ram_mb=chosen.estimated_ram_mb,
            estimated_compute_cost=cost,
            used_cpu_fallback=used_cpu,
            used_deterministic_fallback=used_det,
            routing_trace=trace,
        )

    def _deterministic_decision(
        self, req: RoutingRequest, trace: list[str], reason: str
    ) -> RoutingDecision:
        fb = self._registry.get(_FALLBACK_ID)
        if fb is None or fb.availability not in {ModelAvailability.READY, ModelAvailability.AVAILABLE}:
            return RoutingDecision(
                selected_model_id=None,
                selected_provider=None,
                fallback_model_id=_FALLBACK_ID,
                strategy=req.strategy,
                rationale=reason,
                refused=True,
                refusal_reason="DETERMINISTIC_FALLBACK_UNAVAILABLE",
                routing_trace=trace,
            )
        trace.append(f"fallback={_FALLBACK_ID}")
        return RoutingDecision(
            selected_model_id=fb.model_id,
            selected_provider=fb.provider,
            fallback_model_id=_FALLBACK_ID,
            strategy=req.strategy,
            rationale=reason,
            estimated_vram_mb=0,
            estimated_ram_mb=fb.estimated_ram_mb,
            estimated_compute_cost=0.5,
            used_cpu_fallback=True,
            used_deterministic_fallback=True,
            routing_trace=trace,
        )
