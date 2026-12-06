"""Phase 6 Read-Only Model Intelligence & Observability API (§17)."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.routing import (
    AdaptiveModelRouter,
    GlobalResourceReservationManager,
    ModelDefinition,
    ModelInferenceTrace,
    ModelRegistry,
    Phase6Evaluator,
    RoutingDecision,
    RoutingRequest,
    RoutingStrategy,
    check_lora_qlora_feasibility,
    run_quantization_comparison,
)
from app.api.dependencies import get_application, get_db
from app.platform import orm
from app.platform.db import get_session_factory
from app.security import AuthenticatedOperator, OperatorRole, require_roles

router = APIRouter(prefix="/models", tags=["models"])


@lru_cache(maxsize=1)
def get_model_registry() -> ModelRegistry:
    return ModelRegistry()


@router.get("", response_model=list[ModelDefinition])
@router.get("/registry", response_model=list[ModelDefinition])
def list_models(
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    registry: ModelRegistry = Depends(get_model_registry),
) -> list[ModelDefinition]:
    """Return all registered models and their current availability."""
    return registry.all()


@router.get("/resources")
def get_global_resource_usage(
    _actor: AuthenticatedOperator = Depends(require_roles(OperatorRole.ADMIN)),
    app=Depends(get_application),
) -> dict[str, Any]:
    """Read-only administrative view of global inference resource reservations."""
    mgr = GlobalResourceReservationManager(session_factory=get_session_factory(app.settings))
    return mgr.snapshot()


@router.get("/status", response_model=dict[str, Any])
def model_status(
    strategy: RoutingStrategy = RoutingStrategy.RESOURCE_CONSTRAINED,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    registry: ModelRegistry = Depends(get_model_registry),
) -> dict[str, Any]:
    """Return live availability summary, routing preview, and LoRA/QLoRA feasibility."""
    router_obj = AdaptiveModelRouter(registry)
    decision: RoutingDecision = router_obj.route(
        RoutingRequest(
            agent_role="mission_synthesis",
            task_type="mission_synthesis",
            strategy=strategy,
        )
    )
    feasibility = check_lora_qlora_feasibility()
    quant = run_quantization_comparison(registry=registry)
    return {
        "active_strategy": strategy.value,
        "routing_preview": decision.model_dump(mode="json"),
        "feasibility": feasibility.model_dump(mode="json"),
        "quantization_matrix": quant,
        "models": [m.model_dump(mode="json") for m in registry.all()],
    }


@router.get("/traces", response_model=list[ModelInferenceTrace])
def list_traces(
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    session: Session = Depends(get_db),
) -> list[ModelInferenceTrace]:
    """Return persisted ModelInferenceTraces, or run baseline evaluation preview if empty."""
    rows = list(
        session.execute(
            select(orm.ModelInferenceTraceRow)
            .order_by(orm.ModelInferenceTraceRow.timestamp.desc())
            .limit(100)
        ).scalars()
    )
    if rows:
        return [ModelInferenceTrace.model_validate(r.payload) for r in rows]
    return Phase6Evaluator().evaluate_all()


@router.get("/traces/{trace_id}", response_model=ModelInferenceTrace)
def get_trace(
    trace_id: str,
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
    session: Session = Depends(get_db),
) -> ModelInferenceTrace:
    row = session.get(orm.ModelInferenceTraceRow, trace_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"model trace '{trace_id}' not found")
    return ModelInferenceTrace.model_validate(row.payload)
