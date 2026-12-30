"""local dag execution

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-30 14:52:13.021720

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "workflow_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("node_key", sa.Text(), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("remaining", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), server_default="0", nullable=False),
        sa.Column("revision", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("winner_id", sa.Uuid(), nullable=True),
        sa.Column(
            "result", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("result_digest", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(state = 'SUCCEEDED') = (winner_id IS NOT NULL) AND (state = 'SUCCEEDED') = (result IS NOT NULL) AND (state = 'SUCCEEDED') = (result_digest IS NOT NULL)",
            name="ck_winner",
        ),
        sa.CheckConstraint(
            "state IN ('PENDING','READY','RUNNING','SUCCEEDED','FAILED','SKIPPED','CANCELLED') AND priority BETWEEN 0 AND 100 AND depth BETWEEN 0 AND 3 AND remaining BETWEEN 0 AND 31 AND generation >= 0 AND revision>0",
            name="ck_task_bounds",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "agent_id"],
            ["agent_definitions.owner_id", "agent_definitions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "workflow_id"],
            ["workflows.owner_id", "workflows.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workflow_id", "id", name="uq_task_workflow"),
        sa.UniqueConstraint("workflow_id", "node_key", name="uq_task_key"),
    )
    op.create_index("ix_task_state", "workflow_tasks", ["workflow_id", "state"], unique=False)
    op.create_table(
        "execution_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("revision", sa.BigInteger(), server_default="1", nullable=False),
        sa.CheckConstraint(
            "state IN ('RUNNING','SUCCEEDED','FAILED','TIMED_OUT','CANCELLED') AND (state='RUNNING') = (finished_at IS NULL) AND ordinal>0 AND generation>0 AND deadline>started_at",
            name="ck_attempt",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["workflow_tasks.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "generation", name="uq_attempt_generation"),
        sa.UniqueConstraint("task_id", "id", name="uq_attempt_identity"),
        sa.UniqueConstraint("task_id", "ordinal", name="uq_attempt_ordinal"),
    )
    op.create_index(
        "uq_live_attempt",
        "execution_attempts",
        ["task_id"],
        unique=True,
        postgresql_where=sa.text("state='RUNNING'"),
    )
    op.create_index(
        "uq_winning_attempt",
        "execution_attempts",
        ["task_id"],
        unique=True,
        postgresql_where=sa.text("state='SUCCEEDED'"),
    )
    op.create_table(
        "task_dependencies",
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=False),
        sa.Column("child_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("parent_id <> child_id", name="ck_edge"),
        sa.ForeignKeyConstraint(
            ["workflow_id", "child_id"],
            ["workflow_tasks.workflow_id", "workflow_tasks.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id", "parent_id"],
            ["workflow_tasks.workflow_id", "workflow_tasks.id"],
        ),
        sa.PrimaryKeyConstraint("workflow_id", "parent_id", "child_id"),
    )
    op.create_index(
        "ix_dependency_reverse",
        "task_dependencies",
        ["workflow_id", "child_id", "parent_id"],
        unique=False,
    )
    op.add_column("workflows", sa.Column("start_key", sa.Text(), nullable=True))
    op.add_column("workflows", sa.Column("start_digest", sa.Text(), nullable=True))
    op.add_column("workflows", sa.Column("trace_id", sa.Uuid(), nullable=True))
    op.add_column("workflows", sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("workflows", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("workflows", sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("workflows", sa.Column("deadline", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "workflows", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("workflows", sa.Column("error_code", sa.Text(), nullable=True))
    op.add_column(
        "workflows", sa.Column("generated_count", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "workflows",
        sa.Column(
            "counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "workflows", sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.create_index("ix_run_deadline", "workflows", ["state", "deadline"], unique=False)
    # Add the circular winner reference only after both tables exist.
    op.create_foreign_key(
        "fk_task_winner",
        "workflow_tasks",
        "execution_attempts",
        ["id", "winner_id"],
        ["task_id", "id"],
        deferrable=True,
        initially="DEFERRED",
    )
    op.drop_constraint("ck_draft_state", "workflows", type_="check")
    op.create_check_constraint(
        "ck_run_state",
        "workflows",
        "state IN ('CREATED','QUEUED','RUNNING','CANCELLING','COMPLETED','FAILED','CANCELLED') AND (state IN ('CREATED','CANCELLING','CANCELLED') OR (start_key IS NOT NULL AND deadline IS NOT NULL AND queued_at IS NOT NULL)) AND generated_count BETWEEN 0 AND 16",
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Reject downgrade of a populated execution history rather than erasing results.
    op.create_check_constraint("ck_draft_state", "workflows", "state = 'CREATED'")
    op.drop_constraint("ck_run_state", "workflows", type_="check")
    op.drop_constraint("fk_task_winner", "workflow_tasks", type_="foreignkey")
    op.drop_index("ix_run_deadline", table_name="workflows")
    op.drop_column("workflows", "result")
    op.drop_column("workflows", "counts")
    op.drop_column("workflows", "generated_count")
    op.drop_column("workflows", "error_code")
    op.drop_column("workflows", "cancel_requested_at")
    op.drop_column("workflows", "deadline")
    op.drop_column("workflows", "finished_at")
    op.drop_column("workflows", "started_at")
    op.drop_column("workflows", "queued_at")
    op.drop_column("workflows", "trace_id")
    op.drop_column("workflows", "start_digest")
    op.drop_column("workflows", "start_key")
    op.drop_index("ix_dependency_reverse", table_name="task_dependencies")
    op.drop_table("task_dependencies")
    op.drop_index(
        "uq_winning_attempt",
        table_name="execution_attempts",
        postgresql_where=sa.text("state='SUCCEEDED'"),
    )
    op.drop_index(
        "uq_live_attempt",
        table_name="execution_attempts",
        postgresql_where=sa.text("state='RUNNING'"),
    )
    op.drop_table("execution_attempts")
    op.drop_index("ix_task_state", table_name="workflow_tasks")
    op.drop_table("workflow_tasks")
