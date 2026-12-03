"""phase3 telemetry & event intelligence persistence

Revision ID: b7f3c9d1e2a4
Revises: a1c2d3e4f5a6
Create Date: 2026-09-18 06:25:00.000000

Written by hand to mirror ``app/platform/orm.py`` exactly (the initial and Phase 2
migrations were also hand-written; see ``e85b4ac4260e`` and ``a1c2d3e4f5a6``).
Adds the Phase 3 persistence tables for the Telemetry Intelligence & Event
Intelligence layer:

- ``anomalies``               : detected anomalies (evidence, never a diagnosis).
- ``correlations``            : deterministic anomaly associations (never causation).
- ``incidents``               : formed operational incidents (intelligence lifecycle).
- ``intelligence_runs``       : one machine-readable result per intelligence run.
- ``intelligence_benchmarks`` : reproducible research benchmark records.

These tables are analysis-only. They persist *intelligence about* observed
telemetry and never confer execution authority on any component.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7f3c9d1e2a4"
down_revision: Union[str, None] = "a1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the 5 Phase 3 Telemetry Intelligence persistence tables."""
    op.create_table(
        "anomalies",
        sa.Column("anomaly_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("subsystem", sa.String(length=32), nullable=False),
        sa.Column("metric", sa.String(length=48), nullable=False),
        sa.Column("detector", sa.String(length=24), nullable=False),
        sa.Column("anomaly_class", sa.String(length=24), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("evidence", sa.String(length=16), nullable=False),
        sa.Column("observed_at_s", sa.Float(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("anomaly_id"),
    )
    op.create_index("ix_anomalies_anomaly_class", "anomalies", ["anomaly_class"])
    op.create_index("ix_anomalies_metric", "anomalies", ["metric"])
    op.create_index("ix_anomalies_observed_at_s", "anomalies", ["observed_at_s"])
    op.create_index("ix_anomalies_severity", "anomalies", ["severity"])
    op.create_index("ix_anomalies_spacecraft_id", "anomalies", ["spacecraft_id"])
    op.create_index("ix_anomalies_subsystem", "anomalies", ["subsystem"])
    op.create_index("ix_anomalies_timestamp", "anomalies", ["timestamp"])

    op.create_table(
        "correlations",
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("time_span_s", sa.Float(), nullable=False),
        sa.Column("window_s", sa.Float(), nullable=False),
        sa.Column("anomaly_ids", sa.JSON(), nullable=False),
        sa.Column("subsystems", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("correlation_id"),
    )
    op.create_index("ix_correlations_kind", "correlations", ["kind"])
    op.create_index("ix_correlations_spacecraft_id", "correlations", ["spacecraft_id"])
    op.create_index("ix_correlations_timestamp", "correlations", ["timestamp"])

    op.create_table(
        "incidents",
        sa.Column("incident_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("correlation_key", sa.String(length=80), nullable=False),
        sa.Column("primary_subsystem", sa.String(length=32), nullable=False),
        sa.Column("primary_metric", sa.String(length=48), nullable=False),
        sa.Column("anomaly_class", sa.String(length=24), nullable=False),
        sa.Column("priority_level", sa.String(length=16), nullable=False),
        sa.Column("priority_score", sa.Float(), nullable=False),
        sa.Column("update_count", sa.Integer(), nullable=False),
        sa.Column("start_s", sa.Float(), nullable=False),
        sa.Column("last_update_s", sa.Float(), nullable=False),
        sa.Column("start_time", sa.String(length=40), nullable=False),
        sa.Column("last_update", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("incident_id"),
    )
    op.create_index("ix_incidents_correlation_key", "incidents", ["correlation_key"])
    op.create_index("ix_incidents_last_update", "incidents", ["last_update"])
    op.create_index("ix_incidents_last_update_s", "incidents", ["last_update_s"])
    op.create_index("ix_incidents_primary_subsystem", "incidents", ["primary_subsystem"])
    op.create_index("ix_incidents_priority_level", "incidents", ["priority_level"])
    op.create_index("ix_incidents_severity", "incidents", ["severity"])
    op.create_index("ix_incidents_spacecraft_id", "incidents", ["spacecraft_id"])
    op.create_index("ix_incidents_status", "incidents", ["status"])

    op.create_table(
        "intelligence_runs",
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("scenario", sa.String(length=48), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("anomaly_count", sa.Integer(), nullable=False),
        sa.Column("correlation_count", sa.Integer(), nullable=False),
        sa.Column("incident_count", sa.Integer(), nullable=False),
        sa.Column("ground_truth_faults", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("synthetic", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index("ix_intelligence_runs_scenario", "intelligence_runs", ["scenario"])
    op.create_index("ix_intelligence_runs_spacecraft_id", "intelligence_runs", ["spacecraft_id"])
    op.create_index("ix_intelligence_runs_timestamp", "intelligence_runs", ["timestamp"])

    op.create_table(
        "intelligence_benchmarks",
        sa.Column("experiment_id", sa.String(length=64), nullable=False),
        sa.Column("scenario", sa.String(length=48), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("synthetic", sa.Integer(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("injected_faults", sa.JSON(), nullable=False),
        sa.Column("detected_anomalies", sa.JSON(), nullable=False),
        sa.Column("incidents", sa.JSON(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("experiment_id"),
    )
    op.create_index("ix_intelligence_benchmarks_scenario", "intelligence_benchmarks", ["scenario"])
    op.create_index("ix_intelligence_benchmarks_spacecraft_id", "intelligence_benchmarks", ["spacecraft_id"])
    op.create_index("ix_intelligence_benchmarks_timestamp", "intelligence_benchmarks", ["timestamp"])


def downgrade() -> None:
    """Drop the 5 Phase 3 tables (reverse of upgrade)."""
    op.drop_table("intelligence_benchmarks")
    op.drop_table("intelligence_runs")
    op.drop_table("incidents")
    op.drop_table("correlations")
    op.drop_table("anomalies")
