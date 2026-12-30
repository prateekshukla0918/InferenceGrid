"""create accounts workflow drafts and events

Revision ID: 0001
Revises:
Create Date: 2026-12-30 09:24:55.909586

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email_normalized", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), server_default="owner", nullable=False),
        sa.Column("session_epoch", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('owner','operator')", name="ck_user_role"),
        sa.CheckConstraint(
            "email_normalized = lower(btrim(email_normalized)) AND length(email_normalized) BETWEEN 3 AND 254",
            name="ck_user_email",
        ),
        sa.CheckConstraint("session_epoch >= 0", name="ck_user_epoch"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email_normalized", name="uq_users_email"),
    )
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("definition", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provider_mode", sa.Text(), nullable=False),
        sa.Column("failure_policy", sa.Text(), nullable=False),
        sa.Column("limits", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("event_seq", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("create_key", sa.Text(), nullable=False),
        sa.Column("create_digest", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "failure_policy IN ('fail_fast','continue_independent')", name="ck_draft_policy"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(definition) = 'object' AND jsonb_typeof(limits) = 'object'",
            name="ck_draft_json",
        ),
        sa.CheckConstraint("provider_mode IN ('test','ollama')", name="ck_draft_mode"),
        sa.CheckConstraint("state = 'CREATED'", name="ck_draft_state"),
        sa.CheckConstraint("length(btrim(name)) BETWEEN 1 AND 100", name="ck_draft_name"),
        sa.CheckConstraint(
            "length(create_key) BETWEEN 1 AND 128 AND length(create_digest) = 64",
            name="ck_draft_key",
        ),
        sa.CheckConstraint("revision > 0 AND event_seq > 0", name="ck_draft_revision"),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "create_key", name="uq_workflow_create"),
    )
    op.create_index(
        "ix_workflows_owner_history", "workflows", ["owner_id", "created_at", "id"], unique=False
    )
    op.create_table(
        "execution_events",
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("seq > 0", name="ck_event_seq"),
        sa.ForeignKeyConstraint(["workflow_id"], ["workflows.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("workflow_id", "seq"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("execution_events")
    op.drop_index("ix_workflows_owner_history", table_name="workflows")
    op.drop_table("workflows")
    op.drop_table("users")
