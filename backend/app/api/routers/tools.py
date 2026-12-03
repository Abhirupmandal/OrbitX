"""Tool catalog endpoints (introspection only; execution goes through the gate)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies import get_application
from app.api.schemas import ToolDescriptor
from app.application.container import Application

router = APIRouter(prefix="/tools", tags=["tools"])


@router.get("", response_model=list[ToolDescriptor])
def list_tools(app: Application = Depends(get_application)) -> list[ToolDescriptor]:
    """List every registered tool with its risk class and parameter schema."""
    return [
        ToolDescriptor(
            name=spec.name,
            description=spec.description,
            risk_class=spec.risk_class,
            read_only=spec.read_only,
            parameters=spec.parameters_model.model_json_schema(),
        )
        for spec in app.registry.specs()
    ]


@router.get("/{tool_name}", response_model=ToolDescriptor)
def get_tool(tool_name: str, app: Application = Depends(get_application)) -> ToolDescriptor:
    """Describe a single tool, or 404 if it is not registered."""
    if not app.registry.has(tool_name):
        raise HTTPException(status_code=404, detail=f"unknown tool '{tool_name}'")
    spec = app.registry.get(tool_name)
    return ToolDescriptor(
        name=spec.name,
        description=spec.description,
        risk_class=spec.risk_class,
        read_only=spec.read_only,
        parameters=spec.parameters_model.model_json_schema(),
    )
