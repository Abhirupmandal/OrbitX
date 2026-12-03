"""phase2 digital twin persistence

Revision ID: a1c2d3e4f5a6
Revises: e85b4ac4260e
Create Date: 2026-09-11 07:35:00.000000

Written by hand to mirror ``app/platform/orm.py`` exactly (the initial migration
was also hand-written; see ``e85b4ac4260e``). Adds the Phase 2 persistence
tables for the Digital Twin & Spacecraft State Engine:

- ``telemetry_quality``     : per-sample quality verdicts (never silently dropped).
- ``twin_snapshots``        : immutable, versioned twin snapshots.
- ``twin_state_versions``   : one row per authoritative twin state version.
- ``twin_health_reports``   : deterministic per-subsystem health reports.
- ``twin_faults``           : twin-tracked deterministic faults (terminal resolution).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c2d3e4f5a6"
down_revision: Union[str, None] = "e85b4ac4260e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the 5 Phase 2 Digital Twin persistence tables."""
    op.create_table(
        "telemetry_quality",
        sa.Column("telemetry_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=False),
        sa.Column("problems", sa.JSON(), nullable=False),
        sa.Column("assessed_at_s", sa.Float(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("telemetry_id"),
    )
    op.create_index("ix_telemetry_quality_spacecraft_id", "telemetry_quality", ["spacecraft_id"])
    op.create_index("ix_telemetry_quality_verdict", "telemetry_quality", ["verdict"])

    op.create_table(
        "twin_snapshots",
        sa.Column("snapshot_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("sim_time_s", sa.Float(), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("health", sa.JSON(), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("snapshot_id"),
    )
    op.create_index("ix_twin_snapshots_spacecraft_id", "twin_snapshots", ["spacecraft_id"])
    op.create_index("ix_twin_snapshots_timestamp", "twin_snapshots", ["timestamp"])
    op.create_index("ix_twin_snapshots_version", "twin_snapshots", ["version"])

    op.create_table(
        "twin_state_versions",
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("sim_time_s", sa.Float(), nullable=False),
        sa.Column("mode", sa.String(length=24), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("health", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("version_id"),
    )
    op.create_index("ix_twin_state_versions_spacecraft_id", "twin_state_versions", ["spacecraft_id"])
    op.create_index("ix_twin_state_versions_version", "twin_state_versions", ["version"])

    op.create_table(
        "twin_health_reports",
        sa.Column("report_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("subsystem", sa.String(length=32), nullable=False),
        sa.Column("health", sa.String(length=16), nullable=False),
        sa.Column("computed_at_s", sa.Float(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("faults", sa.JSON(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("report_id"),
    )
    op.create_index("ix_twin_health_reports_spacecraft_id", "twin_health_reports", ["spacecraft_id"])
    op.create_index("ix_twin_health_reports_subsystem", "twin_health_reports", ["subsystem"])

    op.create_table(
        "twin_faults",
        sa.Column("fault_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("subsystem", sa.String(length=32), nullable=False),
        sa.Column("fault_type", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("activated_at_s", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("resolved", sa.Integer(), nullable=False),
        sa.Column("resolved_at_s", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("fault_id"),
    )
    op.create_index("ix_twin_faults_fault_type", "twin_faults", ["fault_type"])
    op.create_index("ix_twin_faults_resolved", "twin_faults", ["resolved"])
    op.create_index("ix_twin_faults_spacecraft_id", "twin_faults", ["spacecraft_id"])


def downgrade() -> None:
    """Drop the 5 Phase 2 tables (reverse of upgrade)."""
    op.drop_table("twin_faults")
    op.drop_table("twin_health_reports")
    op.drop_table("twin_state_versions")
    op.drop_table("twin_snapshots")
    op.drop_table("telemetry_quality")
