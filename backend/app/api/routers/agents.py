"""Agent endpoints (deterministic dummy agents in Phase 1)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_application
from app.api.schemas import AgentDescriptor
from app.application.container import Application

router = APIRouter(prefix="/agents", tags=["agents"])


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
    """List the agent cards available in this deployment."""
    return [_describe(card) for card in app.agents.cards()]


@router.get("/{agent_id}", response_model=AgentDescriptor)
def get_agent(agent_id: str, app: Application = Depends(get_application)) -> AgentDescriptor:
    """Describe a single agent by id, or 404 if it is unknown."""
    agent = app.agents.get(agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"unknown agent '{agent_id}'")
    return _describe(agent.card)
