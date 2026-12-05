"""phase5_1_orchestration_runs

Revision ID: d5e6f7a8b9c0
Revises: c4d8e9f0a1b2
Create Date: 2026-12-05 23:30:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d5e6f7a8b9c0"
down_revision = "c4d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "orchestration_runs",
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("strategy", sa.String(length=32), nullable=False),
        sa.Column("team_status", sa.String(length=24), nullable=False),
        sa.Column("proposal_id", sa.String(length=64), nullable=True),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index(op.f("ix_orchestration_runs_mission_id"), "orchestration_runs", ["mission_id"], unique=False)
    op.create_index(op.f("ix_orchestration_runs_spacecraft_id"), "orchestration_runs", ["spacecraft_id"], unique=False)
    op.create_index(op.f("ix_orchestration_runs_strategy"), "orchestration_runs", ["strategy"], unique=False)
    op.create_index(op.f("ix_orchestration_runs_team_status"), "orchestration_runs", ["team_status"], unique=False)
    op.create_index(op.f("ix_orchestration_runs_timestamp"), "orchestration_runs", ["timestamp"], unique=False)
    op.create_index(op.f("ix_orchestration_runs_trace_id"), "orchestration_runs", ["trace_id"], unique=False)


def downgrade() -> None:
    op.drop_table("orchestration_runs")
