"""phase4c_hitl_approvals

Revision ID: c4d8e9f0a1b2
Revises: b7f3c9d1e2a4
Create Date: 2026-12-05 20:58:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c4d8e9f0a1b2"
down_revision = "b7f3c9d1e2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operators",
        sa.Column("operator_id", sa.String(length=64), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("operator_id"),
    )
    op.create_index(op.f("ix_operators_role"), "operators", ["role"], unique=False)
    op.create_index(op.f("ix_operators_username"), "operators", ["username"], unique=True)

    op.create_table(
        "ai_proposals",
        sa.Column("proposal_id", sa.String(length=64), nullable=False),
        sa.Column("proposal_version", sa.Integer(), nullable=False),
        sa.Column("proposal_hash", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("safety_status", sa.String(length=24), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("proposal_id"),
    )
    op.create_index(op.f("ix_ai_proposals_created_at"), "ai_proposals", ["created_at"], unique=False)
    op.create_index(op.f("ix_ai_proposals_mission_id"), "ai_proposals", ["mission_id"], unique=False)
    op.create_index(op.f("ix_ai_proposals_proposal_hash"), "ai_proposals", ["proposal_hash"], unique=False)
    op.create_index(op.f("ix_ai_proposals_safety_status"), "ai_proposals", ["safety_status"], unique=False)
    op.create_index(op.f("ix_ai_proposals_validation_status"), "ai_proposals", ["validation_status"], unique=False)

    op.create_table(
        "approval_requests",
        sa.Column("approval_id", sa.String(length=64), nullable=False),
        sa.Column("proposal_id", sa.String(length=64), nullable=False),
        sa.Column("proposal_version", sa.Integer(), nullable=False),
        sa.Column("proposal_hash", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.String(length=64), nullable=False),
        sa.Column("spacecraft_id", sa.String(length=64), nullable=False),
        sa.Column("requester_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("required_role", sa.String(length=24), nullable=False),
        sa.Column("safety_evaluation_ref", sa.String(length=128), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("execution_idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("state_version_at_approval", sa.Integer(), nullable=True),
        sa.Column("battery_soc_at_approval", sa.Float(), nullable=True),
        sa.Column("operational_mode_at_approval", sa.String(length=24), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("expires_at", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("approval_id"),
        sa.UniqueConstraint("execution_idempotency_key", name="uq_execution_idempotency_key"),
        sa.UniqueConstraint("idempotency_key", name="uq_approval_idempotency_key"),
    )
    op.create_index(op.f("ix_approval_requests_created_at"), "approval_requests", ["created_at"], unique=False)
    op.create_index(op.f("ix_approval_requests_expires_at"), "approval_requests", ["expires_at"], unique=False)
    op.create_index(op.f("ix_approval_requests_mission_id"), "approval_requests", ["mission_id"], unique=False)
    op.create_index(op.f("ix_approval_requests_proposal_hash"), "approval_requests", ["proposal_hash"], unique=False)
    op.create_index(op.f("ix_approval_requests_proposal_id"), "approval_requests", ["proposal_id"], unique=False)
    op.create_index(op.f("ix_approval_requests_spacecraft_id"), "approval_requests", ["spacecraft_id"], unique=False)
    op.create_index(op.f("ix_approval_requests_status"), "approval_requests", ["status"], unique=False)
    op.create_index(op.f("ix_approval_requests_trace_id"), "approval_requests", ["trace_id"], unique=False)

    op.create_table(
        "approval_decisions",
        sa.Column("decision_id", sa.String(length=64), nullable=False),
        sa.Column("approval_id", sa.String(length=64), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("actor_role", sa.String(length=24), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("proposal_hash_at_decision", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("decision_id"),
    )
    op.create_index(op.f("ix_approval_decisions_actor_id"), "approval_decisions", ["actor_id"], unique=False)
    op.create_index(op.f("ix_approval_decisions_approval_id"), "approval_decisions", ["approval_id"], unique=False)
    op.create_index(op.f("ix_approval_decisions_timestamp"), "approval_decisions", ["timestamp"], unique=False)

    op.create_table(
        "approval_audit_records",
        sa.Column("audit_id", sa.String(length=64), nullable=False),
        sa.Column("approval_id", sa.String(length=64), nullable=False),
        sa.Column("proposal_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("actor_role", sa.String(length=24), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("proposal_hash", sa.String(length=64), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("timestamp", sa.String(length=40), nullable=False),
        sa.PrimaryKeyConstraint("audit_id"),
    )
    op.create_index(
        op.f("ix_approval_audit_records_actor_id"), "approval_audit_records", ["actor_id"], unique=False
    )
    op.create_index(
        op.f("ix_approval_audit_records_approval_id"), "approval_audit_records", ["approval_id"], unique=False
    )
    op.create_index(
        op.f("ix_approval_audit_records_event_type"), "approval_audit_records", ["event_type"], unique=False
    )
    op.create_index(
        op.f("ix_approval_audit_records_proposal_id"), "approval_audit_records", ["proposal_id"], unique=False
    )
    op.create_index(
        op.f("ix_approval_audit_records_timestamp"), "approval_audit_records", ["timestamp"], unique=False
    )


def downgrade() -> None:
    op.drop_table("approval_audit_records")
    op.drop_table("approval_decisions")
    op.drop_table("approval_requests")
    op.drop_table("ai_proposals")
    op.drop_table("operators")
