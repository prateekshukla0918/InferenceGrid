"""distributed dispatch

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-30 18:29:30.472626

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "workers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("instance_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("pool", sa.Text(), nullable=False),
        sa.Column("protocol", sa.Text(), nullable=False),
        sa.Column("capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("token_digest", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "capacity BETWEEN 1 AND 4 AND protocol='1.0' AND state IN ('AVAILABLE','BUSY','STALE','DRAINING','OFFLINE')",
            name="ck_worker_limits",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instance_id", name="uq_worker_instance"),
    )
    op.create_index("ix_pool_heartbeat", "workers", ["pool", "heartbeat_at"], unique=False)
    op.create_index(
        "uq_worker_live_name",
        "workers",
        ["pool", "name"],
        unique=True,
        postgresql_where=sa.text("state IN ('AVAILABLE','BUSY','DRAINING')"),
    )
    op.create_table(
        "dispatch_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("pool", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("relay_token", sa.Uuid(), nullable=True),
        sa.Column("relay_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicates", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("stream_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "generation>0 AND attempts>=0 AND failures>=0 AND duplicates>=0 AND priority BETWEEN 0 AND 100",
            name="ck_dispatch",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id", "task_id"],
            ["workflow_tasks.workflow_id", "workflow_tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "task_id", "generation", name="uq_dispatch_fence"),
        sa.UniqueConstraint("task_id", "generation", name="uq_outbox_generation"),
    )
    op.create_index(
        "ix_outbox_due",
        "dispatch_outbox",
        ["pool", "available_at", "priority"],
        unique=False,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.add_column("execution_attempts", sa.Column("worker_id", sa.Uuid(), nullable=True))
    op.add_column("execution_attempts", sa.Column("dispatch_id", sa.Uuid(), nullable=True))
    op.add_column("execution_attempts", sa.Column("stream_id", sa.Text(), nullable=True))
    op.add_column(
        "execution_attempts", sa.Column("renewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "execution_attempts", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("execution_attempts", sa.Column("base_revision", sa.Integer(), nullable=True))
    op.create_index(
        "ix_attempt_expiry",
        "execution_attempts",
        ["lease_until"],
        unique=False,
        postgresql_where=sa.text("state='RUNNING'"),
    )
    op.create_index("ix_worker_active", "execution_attempts", ["worker_id", "state"], unique=False)
    op.create_foreign_key(
        "fk_attempt_worker", "execution_attempts", "workers", ["worker_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_attempt_dispatch",
        "execution_attempts",
        "dispatch_outbox",
        ["dispatch_id", "task_id", "generation"],
        ["id", "task_id", "generation"],
    )
    op.add_column("workflows", sa.Column("dispatch_pool", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_attempt_lease",
        "execution_attempts",
        "(worker_id IS NULL AND dispatch_id IS NULL AND lease_until IS NULL AND renewed_at IS NULL) OR (worker_id IS NOT NULL AND dispatch_id IS NOT NULL AND lease_until IS NOT NULL AND renewed_at IS NOT NULL AND lease_until<=deadline AND lease_until>renewed_at)",
    )
    op.drop_constraint("ck_attempt", "execution_attempts", type_="check")
    op.create_check_constraint(
        "ck_attempt",
        "execution_attempts",
        "state IN ('RUNNING','SUCCEEDED','FAILED','LOST','TIMED_OUT','CANCELLED') AND (state='RUNNING') = (finished_at IS NULL) AND ordinal>0 AND generation>0 AND deadline>started_at",
    )


def downgrade() -> None:
    """Downgrade schema."""
    # A downgrade cannot silently discard an infrastructure audit trail.
    op.execute(
        "DO $$ BEGIN IF EXISTS(SELECT 1 FROM workers) OR EXISTS(SELECT 1 FROM workflows WHERE dispatch_pool IS NOT NULL) THEN RAISE EXCEPTION 'Distributed history exists'; END IF; END $$"
    )
    op.drop_constraint("ck_attempt_lease", "execution_attempts", type_="check")
    op.drop_constraint("ck_attempt", "execution_attempts", type_="check")
    op.create_check_constraint(
        "ck_attempt",
        "execution_attempts",
        "state IN ('RUNNING','SUCCEEDED','FAILED','TIMED_OUT','CANCELLED') AND (state='RUNNING') = (finished_at IS NULL) AND ordinal>0 AND generation>0 AND deadline>started_at",
    )
    op.drop_column("workflows", "dispatch_pool")
    op.drop_constraint("fk_attempt_dispatch", "execution_attempts", type_="foreignkey")
    op.drop_constraint("fk_attempt_worker", "execution_attempts", type_="foreignkey")
    op.drop_index("ix_worker_active", table_name="execution_attempts")
    op.drop_index(
        "ix_attempt_expiry",
        table_name="execution_attempts",
        postgresql_where=sa.text("state='RUNNING'"),
    )
    op.drop_column("execution_attempts", "base_revision")
    op.drop_column("execution_attempts", "lease_until")
    op.drop_column("execution_attempts", "renewed_at")
    op.drop_column("execution_attempts", "stream_id")
    op.drop_column("execution_attempts", "dispatch_id")
    op.drop_column("execution_attempts", "worker_id")
    op.drop_index(
        "ix_outbox_due", table_name="dispatch_outbox", postgresql_where=sa.text("closed_at IS NULL")
    )
    op.drop_table("dispatch_outbox")
    op.drop_index(
        "uq_worker_live_name",
        table_name="workers",
        postgresql_where=sa.text("state IN ('AVAILABLE','BUSY','DRAINING')"),
    )
    op.drop_index("ix_pool_heartbeat", table_name="workers")
    op.drop_table("workers")
