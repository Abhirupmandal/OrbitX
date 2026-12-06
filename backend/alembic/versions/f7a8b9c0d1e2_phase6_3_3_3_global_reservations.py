"""phase6_3_3_3_global_reservations

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-06 11:55:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "global_resource_reservations",
        sa.Column("reservation_id", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("owner_pid", sa.Integer(), nullable=False),
        sa.Column("model_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("vram_mb", sa.Integer(), nullable=False),
        sa.Column("ram_mb", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at_epoch", sa.Float(), nullable=False),
        sa.Column("expires_at_epoch", sa.Float(), nullable=False),
        sa.Column("released_at_epoch", sa.Float(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("reservation_id"),
    )
    op.create_index("ix_global_resource_reservations_owner_id", "global_resource_reservations", ["owner_id"])
    op.create_index("ix_global_resource_reservations_owner_pid", "global_resource_reservations", ["owner_pid"])
    op.create_index("ix_global_resource_reservations_model_id", "global_resource_reservations", ["model_id"])
    op.create_index("ix_global_resource_reservations_status", "global_resource_reservations", ["status"])
    op.create_index(
        "ix_global_resource_reservations_expires_at_epoch",
        "global_resource_reservations",
        ["expires_at_epoch"],
    )


def downgrade() -> None:
    op.drop_index("ix_global_resource_reservations_expires_at_epoch", table_name="global_resource_reservations")
    op.drop_index("ix_global_resource_reservations_status", table_name="global_resource_reservations")
    op.drop_index("ix_global_resource_reservations_model_id", table_name="global_resource_reservations")
    op.drop_index("ix_global_resource_reservations_owner_pid", table_name="global_resource_reservations")
    op.drop_index("ix_global_resource_reservations_owner_id", table_name="global_resource_reservations")
    op.drop_table("global_resource_reservations")
