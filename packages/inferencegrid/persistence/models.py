from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Timestamped, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email_normalized", name="uq_users_email"),
        CheckConstraint(
            "email_normalized = lower(btrim(email_normalized)) AND length(email_normalized) BETWEEN 3 AND 254",
            name="ck_user_email",
        ),
        CheckConstraint("role IN ('owner','operator')", name="ck_user_role"),
        CheckConstraint("session_epoch >= 0", name="ck_user_epoch"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email_normalized: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, server_default="owner")
    session_epoch: Mapped[int] = mapped_column(BigInteger, server_default="0")
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workflow(Timestamped, Base):
    __tablename__ = "workflows"
    __table_args__ = (
        UniqueConstraint("owner_id", "create_key", name="uq_workflow_create"),
        CheckConstraint("state = 'CREATED'", name="ck_draft_state"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 100", name="ck_draft_name"),
        CheckConstraint("revision > 0 AND event_seq > 0", name="ck_draft_revision"),
        CheckConstraint("provider_mode IN ('test','ollama')", name="ck_draft_mode"),
        CheckConstraint(
            "failure_policy IN ('fail_fast','continue_independent')", name="ck_draft_policy"
        ),
        CheckConstraint(
            "jsonb_typeof(definition) = 'object' AND jsonb_typeof(limits) = 'object'",
            name="ck_draft_json",
        ),
        CheckConstraint(
            "length(create_key) BETWEEN 1 AND 128 AND length(create_digest) = 64",
            name="ck_draft_key",
        ),
        Index("ix_workflows_owner_history", "owner_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    provider_mode: Mapped[str] = mapped_column(Text)
    failure_policy: Mapped[str] = mapped_column(Text)
    limits: Mapped[dict[str, int]] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(BigInteger, server_default="1")
    event_seq: Mapped[int] = mapped_column(BigInteger, server_default="1")
    create_key: Mapped[str] = mapped_column(Text)
    create_digest: Mapped[str] = mapped_column(Text)


class ExecutionEvent(Timestamped, Base):
    __tablename__ = "execution_events"
    __table_args__ = (CheckConstraint("seq > 0", name="ck_event_seq"),)
    workflow_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflows.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[UUID]
