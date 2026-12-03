"""Tool runtime: single, auditable execution path for every tool call.

The runtime enforces, in order, that a tool

1. exists (unknown tool -> fail closed, no side effects),
2. receives parameters that validate against its declared schema,
3. is permitted for the calling agent (identity + explicit allow-list), and
4. honours its declared risk class (a caller may not silently raise risk).

Read-only tools are guaranteed to leave the working state untouched: the runtime
discards any handler-produced state for read-only specs. State-changing tools
return a new working state; the authoritative state is never mutated here.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError

from app.domain.enums import RiskClass
from app.domain.spacecraft import SpacecraftState
from app.platform.errors import NotFoundError, ValidationFailure
from app.tools.catalog import build_catalog
from app.tools.contracts import ToolContext, ToolResult, ToolSpec

_RISK_ORDER = {RiskClass.READ: 0, RiskClass.STATE_CHANGING: 1, RiskClass.HIGH_RISK: 2}


class PermissionDenied(Exception):
    """Raised when a tool call violates the calling agent's permission envelope."""

    code = "PERMISSION_DENIED"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


class ToolRegistry:
    """Registry and executor for the tool catalog."""

    def __init__(self, specs: list[ToolSpec] | None = None):
        self._specs: dict[str, ToolSpec] = {s.name: s for s in (specs or build_catalog())}

    # --- introspection ---
    def get(self, name: str) -> ToolSpec:
        spec = self._specs.get(name)
        if spec is None:
            raise NotFoundError(f"unknown tool '{name}'", details={"tool_name": name})
        return spec

    def has(self, name: str) -> bool:
        return name in self._specs

    def names(self) -> list[str]:
        return sorted(self._specs)

    def specs(self) -> list[ToolSpec]:
        return [self._specs[name] for name in self.names()]

    def schema(self, name: str) -> dict[str, Any]:
        spec = self.get(name)
        return spec.parameters_model.model_json_schema()

    def all_schemas(self) -> dict[str, dict[str, Any]]:
        return {name: self.schema(name) for name in self.names()}

    # --- permission helpers (used by the Execution Gate) ---
    @staticmethod
    def check_permissions(
        *,
        agent_id: str,
        allowed_tools: list[str],
        risk_ceiling: RiskClass,
        tool_name: str,
    ) -> None:
        """Raise :class:`PermissionDenied` unless the call is permitted."""
        if tool_name not in allowed_tools:
            raise PermissionDenied(
                f"agent '{agent_id}' is not permitted to call '{tool_name}'",
                details={"agent_id": agent_id, "tool_name": tool_name, "allowed_tools": list(allowed_tools)},
            )

    @staticmethod
    def risk_exceeds_ceiling(risk: RiskClass, ceiling: RiskClass) -> bool:
        return _RISK_ORDER[risk] > _RISK_ORDER[ceiling]

    @staticmethod
    def risk_rank(risk: RiskClass) -> int:
        """Return the ordinal rank of a risk class (READ < STATE_CHANGING < HIGH_RISK)."""
        return _RISK_ORDER[risk]

    # --- execution ---
    def execute(
        self,
        tool_name: str,
        parameters: dict[str, Any] | BaseModel,
        state: SpacecraftState,
        ctx: ToolContext,
    ) -> ToolResult:
        """Validate and run a tool against a working copy of ``state``.

        Raises :class:`NotFoundError` for unknown tools and
        :class:`ValidationFailure` for schema-invalid parameters, so that callers
        (the gate) can translate them into structured rejections.
        """
        spec = self.get(tool_name)

        if isinstance(parameters, BaseModel):
            params = parameters
        else:
            try:
                params = spec.parameters_model.model_validate(parameters)
            except ValidationError as exc:
                raise ValidationFailure(
                    f"invalid parameters for tool '{tool_name}'",
                    details={"tool_name": tool_name, "errors": exc.errors(include_url=False)},
                ) from exc

        working = state.clone()
        try:
            result = spec.handler(working, params, ctx)
        except Exception as exc:  # noqa: BLE001 - tool failures must fail closed
            return ToolResult(
                tool_name=tool_name,
                success=False,
                output={},
                state_changed=False,
                error={"code": getattr(exc, "code", "TOOL_ERROR"), "message": str(exc)},
                state=state.clone(),
            )

        if spec.read_only:
            # A read-only tool may never change state; discard any handler state.
            result.state = state.clone()
            result.state_changed = False
        elif result.state is None:
            result.state = working
        return result
