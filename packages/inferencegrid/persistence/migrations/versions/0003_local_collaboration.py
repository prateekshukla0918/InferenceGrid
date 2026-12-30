"""local collaboration

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-30 10:47:53.503453

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint("uq_workflow_owner_id", "workflows", ["owner_id", "id"])
    op.create_table(
        "agent_messages",
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("sender_agent_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_agent_id", sa.Uuid(), nullable=False),
        sa.Column("message_type", sa.Text(), nullable=False),
        sa.Column("protocol_version", sa.Text(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("causation_id", sa.Uuid(), nullable=True),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "deadline > created_at AND protocol_version='1.0' AND seq > 0", name="ck_envelope"
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "recipient_agent_id"],
            ["agent_definitions.owner_id", "agent_definitions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "sender_agent_id"],
            ["agent_definitions.owner_id", "agent_definitions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "workflow_id"], ["workflows.owner_id", "workflows.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id", "causation_id"],
            ["agent_messages.workflow_id", "agent_messages.message_id"],
        ),
        sa.PrimaryKeyConstraint("message_id"),
        sa.UniqueConstraint("workflow_id", "message_id", name="uq_workflow_message"),
        sa.UniqueConstraint("workflow_id", "seq", name="uq_message_sequence"),
        sa.UniqueConstraint("workflow_id", "task_id", "message_type", name="uq_interaction_step"),
    )
    op.create_index(
        "ix_agent_correlation",
        "agent_messages",
        ["workflow_id", "correlation_id", "seq"],
        unique=False,
    )
    op.add_column(
        "execution_events",
        sa.Column(
            "data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "workflows",
        sa.Column(
            "context",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "workflows",
        sa.Column("context_revision", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column(
        "workflows",
        sa.Column("collaboration", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        "ck_workflow_context",
        "workflows",
        "context_revision >= 0 AND jsonb_typeof(context)='object' AND octet_length(context::text)<=131072",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_workflow_context", "workflows", type_="check")
    op.drop_column("workflows", "collaboration")
    op.drop_column("workflows", "context_revision")
    op.drop_column("workflows", "context")
    op.drop_column("execution_events", "data")
    op.drop_index("ix_agent_correlation", table_name="agent_messages")
    op.drop_table("agent_messages")
    op.drop_constraint("uq_workflow_owner_id", "workflows", type_="unique")
