"""Allow explicit hosted inference without changing existing runs."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.drop_constraint("ck_draft_mode", "workflows", type_="check")
    op.create_check_constraint(
        "ck_draft_mode", "workflows", "provider_mode IN ('test','ollama','groq')"
    )


def downgrade() -> None:
    # Refuse to relabel or discard existing hosted runs.
    op.drop_constraint("ck_draft_mode", "workflows", type_="check")
    op.create_check_constraint("ck_draft_mode", "workflows", "provider_mode IN ('test','ollama')")
