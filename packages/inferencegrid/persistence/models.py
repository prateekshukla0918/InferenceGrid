from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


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
        UniqueConstraint("owner_id", "id", name="uq_workflow_owner_id"),
        CheckConstraint(
            "context_revision >= 0 AND jsonb_typeof(context)='object' AND octet_length(context::text)<=131072",
            name="ck_workflow_context",
        ),
        UniqueConstraint("owner_id", "create_key", name="uq_workflow_create"),
        CheckConstraint(
            "state IN ('CREATED','QUEUED','RUNNING','CANCELLING','COMPLETED','FAILED','CANCELLED') AND (state IN ('CREATED','CANCELLING','CANCELLED') OR (start_key IS NOT NULL AND deadline IS NOT NULL AND queued_at IS NOT NULL)) AND generated_count BETWEEN 0 AND 16",
            name="ck_run_state",
        ),
        Index("ix_run_deadline", "state", "deadline"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 100", name="ck_draft_name"),
        CheckConstraint("revision > 0 AND event_seq > 0", name="ck_draft_revision"),
        CheckConstraint("provider_mode IN ('test','ollama','groq')", name="ck_draft_mode"),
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
        CheckConstraint(
            "tokens_used>=0 AND tokens_reserved>=0 AND tokens_used+tokens_reserved<=COALESCE((limits->>'token_budget')::integer,16384)",
            name="ck_workflow_tokens",
        ),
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
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    context_revision: Mapped[int] = mapped_column(BigInteger, server_default="0")
    collaboration: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    dispatch_pool: Mapped[str | None] = mapped_column(Text)
    retry_policy: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    use_inference: Mapped[bool] = mapped_column(server_default=text("false"))
    tokens_used: Mapped[int] = mapped_column(server_default="0")
    tokens_reserved: Mapped[int] = mapped_column(server_default="0")
    start_key: Mapped[str | None] = mapped_column(Text)
    start_digest: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[UUID | None]
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(Text)
    generated_count: Mapped[int] = mapped_column(server_default="0")
    counts: Mapped[dict[str, int]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ExecutionEvent(Timestamped, Base):
    __tablename__ = "execution_events"
    __table_args__ = (CheckConstraint("seq > 0", name="ck_event_seq"),)
    workflow_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflows.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[UUID]
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class AgentDefinition(Timestamped, Base):
    __tablename__ = "agent_definitions"
    __table_args__ = (
        UniqueConstraint("owner_id", "id", name="uq_agent_owner_id"),
        UniqueConstraint("owner_id", "name", "version", name="uq_agent_version"),
        CheckConstraint("version > 0 AND length(name) BETWEEN 1 AND 80", name="ck_agent_version"),
        CheckConstraint(
            "role IN ('planner','analysis','verifier','synthesis')", name="ck_agent_role"
        ),
        CheckConstraint(
            "jsonb_typeof(config)='object' AND jsonb_typeof(tool_grants)='array'",
            name="ck_agent_settings",
        ),
        Index(
            "uq_current_agent", "owner_id", "name", unique=True, postgresql_where=text("current")
        ),
        Index("ix_agent_history", "owner_id", "created_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    version: Mapped[int]
    role: Mapped[str] = mapped_column(Text)
    current: Mapped[bool]
    builtin: Mapped[bool]
    enabled: Mapped[bool]
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    tool_grants: Mapped[list[str]] = mapped_column(JSONB)
    capabilities: Mapped[list["AgentCapability"]] = relationship(
        order_by="AgentCapability.capability", lazy="raise"
    )


class AgentCapability(Base):
    __tablename__ = "agent_capabilities"
    __table_args__ = (
        CheckConstraint(
            "version=1 AND capability IN ('workflow.plan','analysis.text','repository.inventory','evidence.verify','report.compose')",
            name="ck_capability_v1",
        ),
        Index("ix_capability_lookup", "capability", "version", "agent_id"),
    )
    agent_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_definitions.id", ondelete="CASCADE"), primary_key=True
    )
    capability: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    constraints: Mapped[dict[str, Any]] = mapped_column(JSONB)


class AgentMessage(Timestamped, Base):
    __tablename__ = "agent_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "workflow_id"], ["workflows.owner_id", "workflows.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["owner_id", "sender_agent_id"], ["agent_definitions.owner_id", "agent_definitions.id"]
        ),
        ForeignKeyConstraint(
            ["owner_id", "recipient_agent_id"],
            ["agent_definitions.owner_id", "agent_definitions.id"],
        ),
        UniqueConstraint("workflow_id", "message_id", name="uq_workflow_message"),
        UniqueConstraint(
            "workflow_id", "task_id", "generation", "message_type", name="uq_interaction_step"
        ),
        UniqueConstraint("workflow_id", "seq", name="uq_message_sequence"),
        ForeignKeyConstraint(
            ["workflow_id", "causation_id"],
            ["agent_messages.workflow_id", "agent_messages.message_id"],
        ),
        CheckConstraint(
            "deadline > created_at AND protocol_version='1.0' AND seq > 0", name="ck_envelope"
        ),
        Index("ix_agent_correlation", "workflow_id", "correlation_id", "seq"),
    )
    message_id: Mapped[UUID] = mapped_column(primary_key=True)
    workflow_id: Mapped[UUID]
    owner_id: Mapped[UUID]
    task_id: Mapped[UUID]
    sender_agent_id: Mapped[UUID]
    recipient_agent_id: Mapped[UUID]
    generation: Mapped[int] = mapped_column(server_default="0")
    message_type: Mapped[str] = mapped_column(Text)
    protocol_version: Mapped[str] = mapped_column(Text)
    seq: Mapped[int] = mapped_column(BigInteger)
    correlation_id: Mapped[UUID]
    causation_id: Mapped[UUID | None]
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    digest: Mapped[str] = mapped_column(Text)


class WorkflowTask(Base):
    __tablename__ = "workflow_tasks"
    __table_args__ = (
        ForeignKeyConstraint(["owner_id", "workflow_id"], ["workflows.owner_id", "workflows.id"]),
        ForeignKeyConstraint(
            ["owner_id", "agent_id"], ["agent_definitions.owner_id", "agent_definitions.id"]
        ),
        UniqueConstraint("workflow_id", "node_key", name="uq_task_key"),
        UniqueConstraint("workflow_id", "id", name="uq_task_workflow"),
        CheckConstraint(
            "state IN ('PENDING','READY','RUNNING','RETRY_WAIT','SUCCEEDED','FAILED','SKIPPED','CANCELLED') AND priority BETWEEN 0 AND 100 AND depth BETWEEN 0 AND 3 AND remaining BETWEEN 0 AND 31 AND generation >= 0 AND revision>0",
            name="ck_task_bounds",
        ),
        CheckConstraint(
            "(state = 'SUCCEEDED') = (winner_id IS NOT NULL) AND (state = 'SUCCEEDED') = (result IS NOT NULL) AND (state = 'SUCCEEDED') = (result_digest IS NOT NULL)",
            name="ck_winner",
        ),
        ForeignKeyConstraint(
            ["id", "winner_id"],
            ["execution_attempts.task_id", "execution_attempts.id"],
            name="fk_task_winner",
            use_alter=True,
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint("(state='RETRY_WAIT') = (retry_at IS NOT NULL)", name="ck_retry_schedule"),
        Index("ix_task_state", "workflow_id", "state"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID]
    owner_id: Mapped[UUID]
    agent_id: Mapped[UUID]
    node_key: Mapped[str] = mapped_column(Text)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB)
    priority: Mapped[int]
    depth: Mapped[int]
    state: Mapped[str] = mapped_column(Text)
    remaining: Mapped[int]
    generation: Mapped[int] = mapped_column(server_default="0")
    revision: Mapped[int] = mapped_column(BigInteger, server_default="1")
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    winner_id: Mapped[UUID | None]
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    result_digest: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workflow_id", "parent_id"], ["workflow_tasks.workflow_id", "workflow_tasks.id"]
        ),
        ForeignKeyConstraint(
            ["workflow_id", "child_id"], ["workflow_tasks.workflow_id", "workflow_tasks.id"]
        ),
        CheckConstraint("parent_id <> child_id", name="ck_edge"),
        Index("ix_dependency_reverse", "workflow_id", "child_id", "parent_id"),
    )
    workflow_id: Mapped[UUID] = mapped_column(primary_key=True)
    parent_id: Mapped[UUID] = mapped_column(primary_key=True)
    child_id: Mapped[UUID] = mapped_column(primary_key=True)


class ExecutionAttempt(Base):
    __tablename__ = "execution_attempts"
    __table_args__ = (
        UniqueConstraint("task_id", "id", name="uq_attempt_identity"),
        UniqueConstraint("task_id", "ordinal", name="uq_attempt_ordinal"),
        UniqueConstraint("task_id", "generation", name="uq_attempt_generation"),
        ForeignKeyConstraint(
            ["dispatch_id", "task_id", "generation"],
            ["dispatch_outbox.id", "dispatch_outbox.task_id", "dispatch_outbox.generation"],
            name="fk_attempt_dispatch",
        ),
        CheckConstraint(
            "(worker_id IS NULL AND dispatch_id IS NULL AND lease_until IS NULL AND renewed_at IS NULL) OR (worker_id IS NOT NULL AND dispatch_id IS NOT NULL AND lease_until IS NOT NULL AND renewed_at IS NOT NULL AND lease_until<=deadline AND lease_until>renewed_at)",
            name="ck_attempt_lease",
        ),
        Index("ix_worker_active", "worker_id", "state"),
        Index("ix_attempt_expiry", "lease_until", postgresql_where=text("state='RUNNING'")),
        CheckConstraint(
            "state IN ('RUNNING','SUCCEEDED','FAILED','LOST','TIMED_OUT','CANCELLED') AND (state='RUNNING') = (finished_at IS NULL) AND ordinal>0 AND generation>0 AND deadline>started_at",
            name="ck_attempt",
        ),
        Index("uq_live_attempt", "task_id", unique=True, postgresql_where=text("state='RUNNING'")),
        Index(
            "uq_winning_attempt", "task_id", unique=True, postgresql_where=text("state='SUCCEEDED'")
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_tasks.id"))
    worker_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("workers.id", name="fk_attempt_worker")
    )
    dispatch_id: Mapped[UUID | None]
    stream_id: Mapped[str | None] = mapped_column(Text)
    renewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    base_revision: Mapped[int | None]
    failure_class: Mapped[str | None] = mapped_column(Text)
    stop_reason: Mapped[str | None] = mapped_column(Text)
    ordinal: Mapped[int]
    generation: Mapped[int]
    state: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(BigInteger, server_default="1")


class Worker(Timestamped, Base):
    __tablename__ = "workers"
    __table_args__ = (
        CheckConstraint(
            "capacity BETWEEN 1 AND 4 AND protocol='1.0' AND state IN ('AVAILABLE','BUSY','STALE','DRAINING','OFFLINE')",
            name="ck_worker_limits",
        ),
        UniqueConstraint("instance_id", name="uq_worker_instance"),
        Index(
            "uq_worker_live_name",
            "pool",
            "name",
            unique=True,
            postgresql_where=text("state IN ('AVAILABLE','BUSY','DRAINING')"),
        ),
        Index("ix_pool_heartbeat", "pool", "heartbeat_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    instance_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(Text)
    pool: Mapped[str] = mapped_column(Text)
    protocol: Mapped[str] = mapped_column(Text)
    capabilities: Mapped[list[str]] = mapped_column(JSONB)
    capacity: Mapped[int]
    token_digest: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DispatchOutbox(Base):
    __tablename__ = "dispatch_outbox"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workflow_id", "task_id"], ["workflow_tasks.workflow_id", "workflow_tasks.id"]
        ),
        UniqueConstraint("task_id", "generation", name="uq_outbox_generation"),
        UniqueConstraint("id", "task_id", "generation", name="uq_dispatch_fence"),
        CheckConstraint(
            "generation>0 AND attempts>=0 AND failures>=0 AND duplicates>=0 AND priority BETWEEN 0 AND 100",
            name="ck_dispatch",
        ),
        Index(
            "ix_outbox_due",
            "pool",
            "available_at",
            "priority",
            postgresql_where=text("closed_at IS NULL"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID]
    workflow_id: Mapped[UUID]
    generation: Mapped[int]
    pool: Mapped[str] = mapped_column(Text)
    priority: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    relay_token: Mapped[UUID | None]
    relay_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(server_default="0")
    failures: Mapped[int] = mapped_column(server_default="0")
    duplicates: Mapped[int] = mapped_column(server_default="0")
    error_code: Mapped[str | None] = mapped_column(Text)
    stream_id: Mapped[str | None] = mapped_column(Text)


class InferenceCall(Timestamped, Base):
    __tablename__ = "inference_calls"
    __table_args__ = (
        UniqueConstraint("attempt_id", "try_no", name="uq_inference_try"),
        CheckConstraint(
            "try_no IN (1,2) AND reserved>=0 AND charged BETWEEN 0 AND reserved AND latency_ms>=0 AND slot=1",
            name="ck_inference_bounds",
        ),
        CheckConstraint(
            "state IN ('RESERVED','SUCCEEDED','HIT','FAILED','REJECTED','REVOKED') AND (state='RESERVED')=(finished_at IS NULL)",
            name="ck_inference_state",
        ),
        Index(
            "uq_inference_active", "slot", unique=True, postgresql_where=text("state='RESERVED'")
        ),
        Index("ix_inference_workflow", "workflow_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(ForeignKey("workflows.id"))
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("execution_attempts.id"))
    try_no: Mapped[int]
    slot: Mapped[int] = mapped_column(server_default="1")
    mode: Mapped[str] = mapped_column(Text)
    capability: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    version: Mapped[str | None] = mapped_column(Text)
    policy: Mapped[str] = mapped_column(Text)
    routing: Mapped[dict[str, str]] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(Text)
    cache_status: Mapped[str] = mapped_column(Text)
    reserved: Mapped[int]
    charged: Mapped[int]
    usage: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    latency_ms: Mapped[int]
    error_code: Mapped[str | None] = mapped_column(Text)
    output_digest: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InferenceCache(Base):
    __tablename__ = "inference_cache"
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
