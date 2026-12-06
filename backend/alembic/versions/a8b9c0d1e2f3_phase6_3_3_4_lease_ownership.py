"""phase6_3_3_4_lease_ownership

Revision ID: a8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2026-12-06 12:05:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a8b9c0d1e2f3"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "global_resource_reservations",
        sa.Column("owner_host", sa.String(length=128), nullable=False, server_default="localhost"),
    )
    op.add_column(
        "global_resource_reservations",
        sa.Column("owner_instance_id", sa.String(length=160), nullable=False, server_default=""),
    )
    op.add_column(
        "global_resource_reservations",
        sa.Column("renewal_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_global_resource_reservations_owner_instance_id",
        "global_resource_reservations",
        ["owner_instance_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_global_resource_reservations_owner_instance_id", table_name="global_resource_reservations")
    op.drop_column("global_resource_reservations", "renewal_count")
    op.drop_column("global_resource_reservations", "owner_instance_id")
    op.drop_column("global_resource_reservations", "owner_host")
