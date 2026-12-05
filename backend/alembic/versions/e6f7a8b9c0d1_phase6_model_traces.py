"""phase6_model_traces

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-05 23:40:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_inference_traces",
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=False),
        sa.Column("task_type", sa.String(length=48), nullable=False),
        sa.Column("routing_strategy", sa.String(length=32), nullable=False),
        sa.Column("fallback_used", sa.Boolean(), nullable=False),
        sa.Column("validation_result", sa.String(length=32), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("trace_id"),
    )
    op.create_index(op.f("ix_model_inference_traces_agent_id"), "model_inference_traces", ["agent_id"], unique=False)
    op.create_index(
        op.f("ix_model_inference_traces_mission_id"), "model_inference_traces", ["mission_id"], unique=False
    )
    op.create_index(op.f("ix_model_inference_traces_model_id"), "model_inference_traces", ["model_id"], unique=False)
    op.create_index(op.f("ix_model_inference_traces_provider"), "model_inference_traces", ["provider"], unique=False)
    op.create_index(
        op.f("ix_model_inference_traces_routing_strategy"),
        "model_inference_traces",
        ["routing_strategy"],
        unique=False,
    )
    op.create_index(
        op.f("ix_model_inference_traces_timestamp"), "model_inference_traces", ["timestamp"], unique=False
    )


def downgrade() -> None:
    op.drop_table("model_inference_traces")
