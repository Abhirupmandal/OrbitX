"""initial schema

Revision ID: e85b4ac4260e
Revises:
Create Date: 2026-09-11 09:03:48.606413

Written by hand: the development SQLite database already contained the schema
(created by ``Base.metadata.create_all``), so autogenerate found no diff against
the live database. A *fresh* database needs the explicit DDL below, which mirrors
``app/platform/orm.py`` exactly.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e85b4ac4260e"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the 8 authoritative persistence tables (docs/DATA_MODEL.md §3)."""
    op.create_table(
        "spacecraft_states",
        sa.Column("state_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("state_id"),
    )
    op.create_index("ix_spacecraft_states_mission_id", "spacecraft_states", ["mission_id"])
    op.create_index("ix_spacecraft_states_spacecraft_id", "spacecraft_states", ["spacecraft_id"])
    op.create_index("ix_spacecraft_states_timestamp", "spacecraft_states", ["timestamp"])

    op.create_table(
        "telemetry",
        sa.Column("telemetry_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("quality", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("telemetry_id"),
    )
    op.create_index("ix_telemetry_mission_id", "telemetry", ["mission_id"])
    op.create_index("ix_telemetry_spacecraft_id", "telemetry", ["spacecraft_id"])
    op.create_index("ix_telemetry_timestamp", "telemetry", ["timestamp"])

    op.create_table(
        "missions",
        sa.Column("mission_id", sa.String(length=64), nullable=False),
        sa.Column("mission_type", sa.String(length=48), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("started_at", sa.String(length=40), nullable=True),
        sa.Column("completed_at", sa.String(length=40), nullable=True),
        sa.PrimaryKeyConstraint("mission_id"),
    )
    op.create_index("ix_missions_mission_type", "missions", ["mission_type"])
    op.create_index("ix_missions_spacecraft_id", "missions", ["spacecraft_id"])
    op.create_index("ix_missions_status", "missions", ["status"])

    op.create_table(
        "events",
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=48), nullable=False),
        sa.Column("source_subsystem", sa.String(length=32), nullable=False),
        sa.Column("source_component", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index("ix_events_mission_id", "events", ["mission_id"])
    op.create_index("ix_events_sequence", "events", ["sequence"])
    op.create_index("ix_events_timestamp", "events", ["timestamp"])
    op.create_index("ix_events_trace_id", "events", ["trace_id"])
    op.create_index("ix_events_type", "events", ["type"])

    op.create_table(
        "actions",
        sa.Column("action_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("tool_name", sa.String(length=48), nullable=False),
        sa.Column("risk_class", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("proposed", sa.JSON(), nullable=False),
        sa.Column("gate", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("executed_at", sa.String(length=40), nullable=True),
        sa.PrimaryKeyConstraint("action_id"),
    )
    op.create_index("ix_actions_mission_id", "actions", ["mission_id"])
    op.create_index("ix_actions_spacecraft_id", "actions", ["spacecraft_id"])
    op.create_index("ix_actions_status", "actions", ["status"])
    op.create_index("ix_actions_tool_name", "actions", ["tool_name"])

    op.create_table(
        "simulations",
        sa.Column("simulation_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("action_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("simulation_id"),
    )
    op.create_index("ix_simulations_action_id", "simulations", ["action_id"])
    op.create_index("ix_simulations_mission_id", "simulations", ["mission_id"])

    op.create_table(
        "faults",
        sa.Column("fault_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("fault_type", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("injected", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("fault_id"),
    )
    op.create_index("ix_faults_fault_type", "faults", ["fault_type"])
    op.create_index("ix_faults_mission_id", "faults", ["mission_id"])

    op.create_table(
        "experiments",
        sa.Column("experiment_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("scenario", sa.String(length=48), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=True),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("mission_success", sa.Float(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("experiment_id"),
    )
    op.create_index("ix_experiments_name", "experiments", ["name"])
    op.create_index("ix_experiments_scenario", "experiments", ["scenario"])


def downgrade() -> None:
    """Drop the 8 tables (reverse of upgrade)."""
    op.drop_table("experiments")
    op.drop_table("faults")
    op.drop_table("simulations")
    op.drop_table("actions")
    op.drop_table("events")
    op.drop_table("missions")
    op.drop_table("telemetry")
    op.drop_table("spacecraft_states")
