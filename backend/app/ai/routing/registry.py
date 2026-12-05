"""Controlled ModelRegistry with live availability tracking (Phase 6 §3)."""
from __future__ import annotations

import httpx

from app.ai.routing.contracts import ModelAvailability, ModelDefinition


def _default_models() -> tuple[ModelDefinition, ...]:
    return (
        ModelDefinition(
            model_id="orbitx-deterministic-baseline",
            model_name="ORBIT-X Deterministic Baseline Reasoner",
            provider="deterministic_fallback",
            architecture="rule_based_deterministic",
            parameter_count="0",
            quantization="NONE",
            context_window=16384,
            estimated_vram_mb=0,
            estimated_ram_mb=32,
            supported_task_types=[
                "mission_synthesis",
                "orbit_check",
                "power_check",
                "telemetry_check",
                "fault_diagnosis",
                "safety_review",
                "thermal_check",
                "attitude_check",
                "comms_check",
                "simulation_check",
            ],
            capabilities=["mission_analysis", "decision_proposal", "deterministic_fallback"],
            latency_profile="ULTRA_LOW",
            availability=ModelAvailability.READY,
            license_metadata="ORBIT-X Internal",
            local_or_remote="LOCAL",
            version="6.0.0",
        ),
        ModelDefinition(
            model_id="mock-ci-reasoner",
            model_name="ORBIT-X Mock CI Provider",
            provider="mock",
            architecture="mock",
            parameter_count="0",
            quantization="NONE",
            context_window=8192,
            estimated_vram_mb=0,
            estimated_ram_mb=16,
            supported_task_types=["mission_synthesis", "fault_diagnosis", "telemetry_check"],
            capabilities=["mission_analysis", "decision_proposal", "testing"],
            latency_profile="ULTRA_LOW",
            availability=ModelAvailability.READY,
            license_metadata="ORBIT-X Internal",
            local_or_remote="LOCAL",
            version="1.0.0",
        ),
        ModelDefinition(
            model_id="qwen2.5:1.5b-q4",
            model_name="Qwen 2.5 1.5B Instruct (Q4_K_M)",
            provider="ollama",
            architecture="qwen2",
            parameter_count="1.5B",
            quantization="INT4",
            context_window=4096,
            estimated_vram_mb=1400,
            estimated_ram_mb=2200,
            supported_task_types=["mission_synthesis", "telemetry_check", "fault_diagnosis"],
            capabilities=["mission_analysis", "decision_proposal", "fast_reasoning"],
            latency_profile="LOW",
            availability=ModelAvailability.UNAVAILABLE,
            license_metadata="Apache-2.0",
            local_or_remote="LOCAL",
            version="2.5",
            configuration={"ollama_tag": "qwen2.5:1.5b"},
        ),
        ModelDefinition(
            model_id="qwen2.5:3b-q4",
            model_name="Qwen 2.5 3B Instruct (Q4_K_M)",
            provider="ollama",
            architecture="qwen2",
            parameter_count="3B",
            quantization="INT4",
            context_window=8192,
            estimated_vram_mb=2600,
            estimated_ram_mb=3600,
            supported_task_types=["mission_synthesis", "fault_diagnosis", "safety_review"],
            capabilities=["mission_analysis", "decision_proposal", "structured_reasoning"],
            latency_profile="MEDIUM",
            availability=ModelAvailability.UNAVAILABLE,
            license_metadata="Apache-2.0",
            local_or_remote="LOCAL",
            version="2.5",
            configuration={"ollama_tag": "qwen2.5:3b"},
        ),
        ModelDefinition(
            model_id="llama3.2:3b-q8",
            model_name="Llama 3.2 3B Instruct (INT8)",
            provider="llama_cpp",
            architecture="llama",
            parameter_count="3B",
            quantization="INT8",
            context_window=8192,
            estimated_vram_mb=4200,
            estimated_ram_mb=5200,
            supported_task_types=["mission_synthesis", "fault_diagnosis", "safety_review"],
            capabilities=["mission_analysis", "decision_proposal", "structured_reasoning"],
            latency_profile="HIGH",
            availability=ModelAvailability.UNAVAILABLE,
            license_metadata="Llama-3.2-Community",
            local_or_remote="LOCAL",
            version="3.2",
        ),
        ModelDefinition(
            model_id="phi3.5:3.8b-fp16",
            model_name="Phi 3.5 Mini 3.8B (FP16)",
            provider="llama_cpp",
            architecture="phi3",
            parameter_count="3.8B",
            quantization="FP16",
            context_window=4096,
            estimated_vram_mb=7800,
            estimated_ram_mb=9000,
            supported_task_types=["mission_synthesis", "fault_diagnosis"],
            capabilities=["mission_analysis", "decision_proposal"],
            latency_profile="HIGH",
            availability=ModelAvailability.UNAVAILABLE,
            license_metadata="MIT",
            local_or_remote="LOCAL",
            version="3.5",
        ),
    )


class ModelRegistry:
    """Registry of approved local/deterministic models with explicit availability."""

    def __init__(self, models: tuple[ModelDefinition, ...] | None = None) -> None:
        items = models if models is not None else _default_models()
        self._models: dict[str, ModelDefinition] = {m.model_id: m.model_copy(deep=True) for m in items}

    def all(self) -> list[ModelDefinition]:
        return [self._models[k] for k in sorted(self._models)]

    def get(self, model_id: str) -> ModelDefinition | None:
        return self._models.get(model_id)

    def set_availability(self, model_id: str, availability: ModelAvailability) -> None:
        if model_id in self._models:
            self._models[model_id] = self._models[model_id].model_copy(
                update={"availability": availability}
            )

    def probe_ollama(self, base_url: str = "http://127.0.0.1:11434") -> list[str]:
        """Probe local Ollama daemon and mark matching models READY/UNAVAILABLE."""
        ready_ids: list[str] = []
        try:
            resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.0)
            resp.raise_for_status()
            tags = {m.get("name") for m in resp.json().get("models", [])}
        except Exception:
            tags = set()

        for mid, mdef in self._models.items():
            if mdef.provider == "ollama":
                tag = mdef.configuration.get("ollama_tag", mid)
                if tag in tags:
                    self.set_availability(mid, ModelAvailability.READY)
                    ready_ids.append(mid)
                else:
                    self.set_availability(mid, ModelAvailability.UNAVAILABLE)
        return ready_ids
