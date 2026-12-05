"""Phase 6 Adaptive Model Intelligence & Compute-Aware Inference package."""
from app.ai.routing.adapters import LlamaCppModelAdapter, MockModelProvider
from app.ai.routing.contracts import (
    HardwareBudget,
    ModelAvailability,
    ModelDefinition,
    ModelInferenceTrace,
    RoutingDecision,
    RoutingRequest,
    RoutingStrategy,
)
from app.ai.routing.dataset import DatasetPipeline, DatasetSplit, TrainingExample
from app.ai.routing.experiments import (
    LoRAExperimentConfig,
    Phase6Evaluator,
    QLoRAExperimentConfig,
    QuantizationExperimentConfig,
    TrainingFeasibilityReport,
    check_lora_qlora_feasibility,
    run_quantization_comparison,
)
from app.ai.routing.registry import ModelRegistry
from app.ai.routing.router import AdaptiveModelRouter

__all__ = [
    "AdaptiveModelRouter",
    "DatasetPipeline",
    "DatasetSplit",
    "HardwareBudget",
    "LlamaCppModelAdapter",
    "LoRAExperimentConfig",
    "MockModelProvider",
    "ModelAvailability",
    "ModelDefinition",
    "ModelInferenceTrace",
    "ModelRegistry",
    "Phase6Evaluator",
    "QLoRAExperimentConfig",
    "QuantizationExperimentConfig",
    "RoutingDecision",
    "RoutingRequest",
    "RoutingStrategy",
    "TrainingExample",
    "TrainingFeasibilityReport",
    "check_lora_qlora_feasibility",
    "run_quantization_comparison",
]
