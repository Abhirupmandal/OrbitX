"""Phase 5 Dynamic Intelligence Formation & Multi-Agent Orchestration package."""
from app.ai.formation.contracts import (
    AgentDefinition,
    AgentHandoff,
    ConflictItem,
    CriticReport,
    ExcludedAgent,
    FormationPlan,
    IntelligenceRequirement,
    OrchestrationRunTrace,
    ResourceBudget,
    ResourceUsage,
    SpecialistOutput,
    TaskDefinition,
    TaskExecutionRecord,
    TaskStatus,
    TeamFormationStrategy,
    TeamResult,
    TeamRevisionRecord,
    VerificationReport,
)
from app.ai.formation.critic import CriticAgent, VerificationAgent
from app.ai.formation.evaluation import BaselineMetricRecord, Phase5Evaluator
from app.ai.formation.meta_agent import MetaAgent
from app.ai.formation.orchestrator import MultiAgentOrchestrator
from app.ai.formation.registry import ControlledAgentRegistry
from app.ai.formation.requirements import IntelligenceRequirementAnalyzer
from app.ai.formation.specialists import SpecialistRunner
from app.ai.formation.task_graph import TaskDependencyGraph, TaskGraphValidationError
from app.ai.formation.team_engine import DynamicTeamFormationEngine, validate_capability_coverage

__all__ = [
    "AgentDefinition",
    "AgentHandoff",
    "BaselineMetricRecord",
    "ConflictItem",
    "ControlledAgentRegistry",
    "CriticAgent",
    "CriticReport",
    "DynamicTeamFormationEngine",
    "validate_capability_coverage",
    "ExcludedAgent",
    "FormationPlan",
    "IntelligenceRequirement",
    "IntelligenceRequirementAnalyzer",
    "MetaAgent",
    "MultiAgentOrchestrator",
    "OrchestrationRunTrace",
    "Phase5Evaluator",
    "ResourceBudget",
    "ResourceUsage",
    "SpecialistOutput",
    "SpecialistRunner",
    "TaskDefinition",
    "TaskDependencyGraph",
    "TaskExecutionRecord",
    "TaskGraphValidationError",
    "TaskStatus",
    "TeamFormationStrategy",
    "TeamResult",
    "TeamRevisionRecord",
    "VerificationAgent",
    "VerificationReport",
]
