"""Task Dependency Graph (DAG) with cycle detection and parallel batching (Phase 5 §11–12)."""
from __future__ import annotations

from collections import deque

from app.ai.formation.contracts import ResourceBudget, TaskDefinition
from app.ai.formation.registry import ControlledAgentRegistry


class TaskGraphValidationError(ValueError):
    """Raised when a TaskDefinition set violates DAG, agent, or permission invariants."""


class TaskDependencyGraph:
    """Validated Directed Acyclic Graph of TaskDefinitions."""

    def __init__(
        self,
        tasks: list[TaskDefinition],
        *,
        registry: ControlledAgentRegistry,
        budget: ResourceBudget | None = None,
    ) -> None:
        self._tasks: dict[str, TaskDefinition] = {}
        for t in tasks:
            if t.task_id in self._tasks:
                raise TaskGraphValidationError(f"duplicate task_id '{t.task_id}'")
            self._tasks[t.task_id] = t

        if budget is not None and len(self._tasks) > budget.max_active_tasks:
            raise TaskGraphValidationError(
                f"task count {len(self._tasks)} exceeds max_active_tasks={budget.max_active_tasks}"
            )

        self._validate_tasks(registry)
        self._batches = self._compute_topological_batches()

    def _validate_tasks(self, registry: ControlledAgentRegistry) -> None:
        for t in self._tasks.values():
            agent_def = registry.get(t.assigned_agent_id)
            if agent_def is None:
                raise TaskGraphValidationError(f"unknown assigned_agent_id '{t.assigned_agent_id}'")
            if not agent_def.enabled:
                raise TaskGraphValidationError(f"assigned agent '{t.assigned_agent_id}' is disabled")
            if t.required_capability not in agent_def.capabilities:
                raise TaskGraphValidationError(
                    f"agent '{t.assigned_agent_id}' lacks capability '{t.required_capability}'"
                )
            if t.task_type not in agent_def.supported_task_types:
                raise TaskGraphValidationError(
                    f"agent '{t.assigned_agent_id}' does not support task_type '{t.task_type}'"
                )
            if agent_def.risk_ceiling != "READ":
                raise TaskGraphValidationError(
                    f"agent '{t.assigned_agent_id}' has invalid risk_ceiling '{agent_def.risk_ceiling}'"
                )
            for dep in t.dependencies:
                if dep not in self._tasks:
                    raise TaskGraphValidationError(
                        f"task '{t.task_id}' depends on missing task '{dep}'"
                    )
                if dep == t.task_id:
                    raise TaskGraphValidationError(f"task '{t.task_id}' cannot depend on itself")

    def _compute_topological_batches(self) -> list[list[str]]:
        in_degree: dict[str, int] = {tid: len(t.dependencies) for tid, t in self._tasks.items()}
        dependents: dict[str, list[str]] = {tid: [] for tid in self._tasks}
        for tid, t in self._tasks.items():
            for dep in t.dependencies:
                dependents[dep].append(tid)

        queue: deque[str] = deque(sorted(tid for tid, deg in in_degree.items() if deg == 0))
        batches: list[list[str]] = []
        visited = 0

        while queue:
            batch = list(queue)
            queue.clear()
            batches.append(batch)
            for tid in batch:
                visited += 1
                for nxt in sorted(dependents[tid]):
                    in_degree[nxt] -= 1
                    if in_degree[nxt] == 0:
                        queue.append(nxt)

        if visited != len(self._tasks):
            raise TaskGraphValidationError("circular dependency detected in task graph")
        return batches

    def batches(self) -> list[list[str]]:
        return [list(b) for b in self._batches]

    def task(self, task_id: str) -> TaskDefinition:
        return self._tasks[task_id]

    def all_tasks(self) -> list[TaskDefinition]:
        return list(self._tasks.values())
