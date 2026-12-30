"""inference accounting

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-30 20:27:08.169478

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "inference_cache",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("owner_id", "key"),
    )
    op.create_index(
        op.f("ix_inference_cache_expires_at"), "inference_cache", ["expires_at"], unique=False
    )
    op.create_table(
        "inference_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("try_no", sa.Integer(), nullable=False),
        sa.Column("slot", sa.Integer(), server_default="1", nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("capability", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("policy", sa.Text(), nullable=False),
        sa.Column("routing", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("cache_status", sa.Text(), nullable=False),
        sa.Column("reserved", sa.Integer(), nullable=False),
        sa.Column("charged", sa.Integer(), nullable=False),
        sa.Column("usage", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("output_digest", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('RESERVED','SUCCEEDED','HIT','FAILED','REJECTED','REVOKED') AND (state='RESERVED')=(finished_at IS NULL)",
            name="ck_inference_state",
        ),
        sa.CheckConstraint(
            "try_no IN (1,2) AND reserved>=0 AND charged BETWEEN 0 AND reserved AND latency_ms>=0 AND slot=1",
            name="ck_inference_bounds",
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["execution_attempts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("attempt_id", "try_no", name="uq_inference_try"),
    )
    op.create_index(
        "ix_inference_workflow", "inference_calls", ["workflow_id", "created_at"], unique=False
    )
    op.create_index(
        "uq_inference_active",
        "inference_calls",
        ["slot"],
        unique=True,
        postgresql_where=sa.text("state='RESERVED'"),
    )
    op.add_column(
        "workflows",
        sa.Column("use_inference", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "workflows", sa.Column("tokens_used", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "workflows", sa.Column("tokens_reserved", sa.Integer(), server_default="0", nullable=False)
    )
    op.create_check_constraint(
        "ck_workflow_tokens",
        "workflows",
        "tokens_used>=0 AND tokens_reserved>=0 AND tokens_used+tokens_reserved<=COALESCE((limits->>'token_budget')::integer,16384)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "DO $$ BEGIN IF EXISTS(SELECT 1 FROM inference_calls) OR EXISTS(SELECT 1 FROM workflows WHERE use_inference) THEN RAISE EXCEPTION 'Inference history exists'; END IF; END $$"
    )
    op.drop_constraint("ck_workflow_tokens", "workflows", type_="check")
    op.drop_column("workflows", "tokens_reserved")
    op.drop_column("workflows", "tokens_used")
    op.drop_column("workflows", "use_inference")
    op.drop_index(
        "uq_inference_active",
        table_name="inference_calls",
        postgresql_where=sa.text("state='RESERVED'"),
    )
    op.drop_index("ix_inference_workflow", table_name="inference_calls")
    op.drop_table("inference_calls")
    op.drop_index(op.f("ix_inference_cache_expires_at"), table_name="inference_cache")
    op.drop_table("inference_cache")
