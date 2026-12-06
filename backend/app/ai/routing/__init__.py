"""Phase 6 Adaptive Model Intelligence & Compute-Aware Inference package."""
from app.ai.routing.adapters import LlamaCppModelAdapter, MockModelProvider
from app.ai.routing.budget import (
    SERVER_APPROVED_HARDWARE_BUDGET,
    BudgetReservation,
    HardwareBudgetEnforcer,
    clamp_hardware_budget,
)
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
from app.ai.routing.executor import (
    PROVIDER_CAPABILITIES,
    BoundedExecutionResult,
    BoundedInferenceExecutor,
    ProviderTimeoutCapability,
    probe_gpu_memory_mb,
    run_in_isolated_process,
)
from app.ai.routing.experiments import (
    LoRAExperimentConfig,
    Phase6Evaluator,
    QLoRAExperimentConfig,
    QuantizationExperimentConfig,
    TrainingFeasibilityReport,
    check_lora_qlora_feasibility,
    run_quantization_comparison,
)
from app.ai.routing.global_governance import (
    GlobalReservationResult,
    GlobalResourceLimits,
    GlobalResourceReservationManager,
)
from app.ai.routing.registry import ModelRegistry
from app.ai.routing.router import AdaptiveModelRouter

__all__ = [
    "AdaptiveModelRouter",
    "BoundedExecutionResult",
    "BoundedInferenceExecutor",
    "BudgetReservation",
    "PROVIDER_CAPABILITIES",
    "ProviderTimeoutCapability",
    "SERVER_APPROVED_HARDWARE_BUDGET",
    "clamp_hardware_budget",
    "probe_gpu_memory_mb",
    "run_in_isolated_process",
    "DatasetPipeline",
    "DatasetSplit",
    "GlobalReservationResult",
    "GlobalResourceLimits",
    "GlobalResourceReservationManager",
    "HardwareBudget",
    "HardwareBudgetEnforcer",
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
