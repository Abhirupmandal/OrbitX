"""Agent endpoints (Phase 1 dummy agents + Phase 5 ControlledAgentRegistry)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.ai.formation.registry import ControlledAgentRegistry
from app.api.dependencies import get_application
from app.api.schemas import AgentDescriptor
from app.application.container import Application
from app.security import AuthenticatedOperator, OperatorRole, require_roles

router = APIRouter(prefix="/agents", tags=["agents"])
_controlled_registry = ControlledAgentRegistry()


def _describe(card) -> AgentDescriptor:
    return AgentDescriptor(
        agent_id=card.agent_id,
        role=card.role,
        capabilities=list(card.capabilities),
        allowed_tools=list(card.allowed_tools),
        risk_ceiling=card.risk_ceiling,
        model_configuration=dict(card.model_configuration),
        status=card.status.value,
        health=card.health.value,
    )


@router.get("", response_model=list[AgentDescriptor])
def list_agents(app: Application = Depends(get_application)) -> list[AgentDescriptor]:
    """List the Phase 1 agent cards available in this deployment."""
    return [_describe(card) for card in app.agents.cards()]


@router.get("/registry", response_model=list[dict[str, Any]])
def list_controlled_registry(
    _actor: AuthenticatedOperator = Depends(
        require_roles(OperatorRole.VIEWER, OperatorRole.OPERATOR, OperatorRole.ADMIN)
    ),
) -> list[dict[str, Any]]:
    """Return the trusted Phase 5 ControlledAgentRegistry definitions."""
    return [d.model_dump(mode="json") for d in _controlled_registry.all()]


@router.get("/{agent_id}", response_model=dict[str, Any])
def get_agent(
    agent_id: str,
    app: Application = Depends(get_application),
) -> dict[str, Any]:
    """Describe a single agent by id (Phase 5 registry or Phase 1 registry)."""
    defn = _controlled_registry.get(agent_id)
    if defn is not None:
        return defn.model_dump(mode="json")
    agent = app.agents.get(agent_id)
    if agent is not None:
        return _describe(agent.card).model_dump(mode="json")
    raise HTTPException(status_code=404, detail=f"unknown agent '{agent_id}'")
