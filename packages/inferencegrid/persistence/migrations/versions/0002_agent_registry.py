"""agent registry

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-30 10:45:11.723109

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "agent_definitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tool_grants", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(config)='object' AND jsonb_typeof(tool_grants)='array'",
            name="ck_agent_settings",
        ),
        sa.CheckConstraint(
            "role IN ('planner','analysis','verifier','synthesis')", name="ck_agent_role"
        ),
        sa.CheckConstraint(
            "version > 0 AND length(name) BETWEEN 1 AND 80", name="ck_agent_version"
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "id", name="uq_agent_owner_id"),
        sa.UniqueConstraint("owner_id", "name", "version", name="uq_agent_version"),
    )
    op.create_index(
        "ix_agent_history", "agent_definitions", ["owner_id", "created_at", "id"], unique=False
    )
    op.create_index(
        "uq_current_agent",
        "agent_definitions",
        ["owner_id", "name"],
        unique=True,
        postgresql_where=sa.text("current"),
    )
    op.create_table(
        "agent_capabilities",
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("capability", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("constraints", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "version=1 AND capability IN ('workflow.plan','analysis.text','repository.inventory','evidence.verify','report.compose')",
            name="ck_capability_v1",
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_definitions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("agent_id", "capability", "version"),
    )
    op.create_index(
        "ix_capability_lookup",
        "agent_capabilities",
        ["capability", "version", "agent_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_capability_lookup", table_name="agent_capabilities")
    op.drop_table("agent_capabilities")
    op.drop_index(
        "uq_current_agent", table_name="agent_definitions", postgresql_where=sa.text("current")
    )
    op.drop_index("ix_agent_history", table_name="agent_definitions")
    op.drop_table("agent_definitions")
