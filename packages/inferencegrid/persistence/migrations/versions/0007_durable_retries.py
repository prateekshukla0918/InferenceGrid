"""Durable retries and per-generation agent receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"

BOUNDS = "state IN ('PENDING','READY','RUNNING','SUCCEEDED','FAILED','SKIPPED','CANCELLED') AND priority BETWEEN 0 AND 100 AND depth BETWEEN 0 AND 3 AND remaining BETWEEN 0 AND 31 AND generation >= 0 AND revision>0"


def steps(columns: list[str]) -> None:
    op.drop_constraint("uq_interaction_step", "agent_messages", type_="unique")
    op.create_unique_constraint(
        "uq_interaction_step",
        "agent_messages",
        ["workflow_id", "task_id", *columns, "message_type"],
    )


def upgrade() -> None:
    op.add_column(
        "workflows",
        sa.Column("retry_policy", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.add_column("workflow_tasks", sa.Column("retry_at", sa.DateTime(timezone=True)))
    op.drop_constraint("ck_task_bounds", "workflow_tasks", type_="check")
    op.create_check_constraint(
        "ck_task_bounds", "workflow_tasks", BOUNDS.replace("'RUNNING'", "'RUNNING','RETRY_WAIT'")
    )
    op.create_check_constraint(
        "ck_retry_schedule", "workflow_tasks", "(state='RETRY_WAIT') = (retry_at IS NOT NULL)"
    )
    for field in ("failure_class", "stop_reason"):
        op.add_column("execution_attempts", sa.Column(field, sa.Text()))
    op.add_column(
        "agent_messages", sa.Column("generation", sa.Integer(), nullable=False, server_default="0")
    )
    steps(["generation"])


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS(SELECT FROM execution_attempts WHERE failure_class IS NOT NULL)
              OR EXISTS(SELECT FROM workflow_tasks WHERE retry_at IS NOT NULL)
              OR EXISTS(SELECT FROM workflows WHERE retry_policy <> '{}'::jsonb)
            THEN RAISE EXCEPTION 'Retry history exists';
            END IF;
        END $$
    """)
    steps([])
    op.drop_column("agent_messages", "generation")
    for field in ("failure_class", "stop_reason"):
        op.drop_column("execution_attempts", field)
    op.drop_constraint("ck_retry_schedule", "workflow_tasks", type_="check")
    op.drop_constraint("ck_task_bounds", "workflow_tasks", type_="check")
    op.create_check_constraint("ck_task_bounds", "workflow_tasks", BOUNDS)
    op.drop_column("workflow_tasks", "retry_at")
    op.drop_column("workflows", "retry_policy")
