"""Shared transactional state machine. Lock the workflow before any task or attempt."""

import hashlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4, uuid5

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.agents.catalog import Role
from inferencegrid.agents.context import Bounds, Grant, Workspace, deny
from inferencegrid.errors import ServiceError
from inferencegrid.inference.analysis import fingerprint
from inferencegrid.inference.catalog import Model
from inferencegrid.inference.ledger import revoke
from inferencegrid.persistence.models import (
    DispatchOutbox,
    ExecutionEvent,
    InferenceCall,
    Workflow,
)
from inferencegrid.persistence.models import ExecutionAttempt as Attempt
from inferencegrid.persistence.models import TaskDependency as EdgeRow
from inferencegrid.persistence.models import WorkflowTask as NodeRow
from inferencegrid.protocols.agents import (
    Analysis,
    Failure,
    Output,
    Plan,
    PlanInput,
    Report,
    Task,
    canonical,
)

from .admission import Spec, addition, analysis, analysis_needs, compile_draft
from .contracts import Draft, Graph, Limits
from .exchange import Exchange, Invocation, Ticket
from .graph import Ready
from .lifecycle import ATTEMPT_EDGES, TASK_EDGES, TERMINAL, WORKFLOW_EDGES, check, require_draft
from .retry import RetryPolicy, classify


async def clock(db: AsyncSession) -> datetime:
    now = await db.scalar(select(func.clock_timestamp()))
    assert isinstance(now, datetime)
    return now


def conflict() -> ServiceError:
    return ServiceError(409, "INVALID_TRANSITION", "This execution has already changed.")


def new_node(row: Workflow, spec: Spec, count: int) -> NodeRow:
    return NodeRow(
        id=spec.id,
        owner_id=row.owner_id,
        workflow_id=row.id,
        node_key=spec.key,
        agent_id=spec.agent,
        priority=spec.priority,
        spec=spec.model_dump(mode="json"),
        depth=spec.depth,
        state="PENDING",
        remaining=count,
    )


@dataclass(frozen=True)
class Lease:
    worker: UUID
    instance: UUID
    dispatch: UUID
    stream: str
    seconds: float
    reclaimed: bool


class Execution:
    def __init__(self, db: AsyncSession, owner: UUID, workflow: UUID, pool: str | None = None):
        self.pool = pool
        self.db = db
        self.space = Workspace(db, owner, workflow)
        self.ready: list[Ready] = []

    async def lock(self) -> Workflow:
        row = await self.space.workflow(lock=True)
        if row.state != "CREATED" and row.dispatch_pool != self.pool:
            raise conflict()
        return row

    def event(self, row: Workflow, kind: str, **data: object) -> None:
        row.event_seq += 1
        row.revision += 1
        self.db.add(
            ExecutionEvent(
                workflow_id=row.id,
                seq=row.event_seq,
                kind=kind,
                correlation_id=row.trace_id or uuid4(),
                data=data,
                created_at=func.clock_timestamp(),
            )
        )

    def transition(
        self, row: Workflow, state: str, now: datetime, error: str | None = None
    ) -> None:
        previous = row.state
        check(WORKFLOW_EDGES, previous, state)
        row.state = state
        if state in TERMINAL:
            row.finished_at = now
            row.error_code = error
        name = (
            "cancellation_requested"
            if state == "CANCELLING"
            else "started"
            if state == "RUNNING"
            else state.lower()
        )
        self.event(row, "workflow." + name, previous=previous, state=state, error_code=error)

    def change(
        self,
        row: Workflow,
        node: NodeRow,
        state: str,
        now: datetime,
        error: str | None = None,
        attempt: UUID | None = None,
    ) -> None:
        previous = node.state
        check(TASK_EDGES, previous, state)
        counts = dict(row.counts)
        counts[previous] -= 1
        counts[state] = counts.get(state, 0) + 1
        row.counts = counts
        node.state = state
        node.revision += 1
        if state != "RETRY_WAIT":
            node.retry_at = None
        if state == "READY":
            if node.remaining or row.state != "RUNNING":
                raise conflict()
            node.generation += 1
            node.ready_at = now
            node.started_at = node.finished_at = node.error_code = None
            if self.pool:
                self.dispatch(row, node, now)
            self.ready.append(Ready(-node.priority, now, node.id, node.generation))
        elif state == "RUNNING":
            node.started_at = now
        elif state == "RETRY_WAIT":
            node.error_code = error
        else:
            node.finished_at = now
            node.error_code = error
        self.event(
            row,
            "task." + ("started" if state == "RUNNING" else state.lower()),
            task_id=str(node.id),
            node_key=node.node_key,
            causation_id=str(attempt) if attempt else None,
            duration_ms=(now - node.started_at).total_seconds() * 1000
            if node.started_at and previous == "RUNNING"
            else None,
            generation=node.generation,
            attempt_id=str(attempt) if attempt else None,
            previous=previous,
            state=state,
            error_code=error,
            agent_id=str(node.agent_id),
        )

    def dispatch(self, row: Workflow, node: NodeRow, now: datetime) -> None:
        assert self.pool and node.state == "READY" and row.state == "RUNNING"
        self.db.add(
            DispatchOutbox(
                id=uuid4(),
                pool=self.pool,
                workflow_id=row.id,
                task_id=node.id,
                generation=node.generation,
                priority=node.priority,
                created_at=now,
                available_at=now,
            )
        )

    async def admit(
        self,
        key: str,
        etag: str,
        trace: UUID,
        models: tuple[Model, ...] = (),
        retry: RetryPolicy | None = None,
    ) -> tuple[Workflow, bool]:
        row = await self.lock()
        digest = hashlib.sha256(etag.encode()).hexdigest()
        if row.start_key is not None:
            if row.start_key != key or digest != row.start_digest:
                raise ServiceError(
                    409, "IDEMPOTENCY_CONFLICT", "This run has already been admitted."
                )
            return row, False
        require_draft(row.state)
        if etag != f'"{row.revision}"':
            raise ServiceError(412, "STALE_REVISION", "Refresh the workflow.")
        if row.collaboration:
            raise conflict()
        draft = Draft.model_validate(
            dict(
                name=row.name,
                graph=row.definition,
                limits=row.limits,
                provider_mode=row.provider_mode,
                failure_policy=row.failure_policy,
            )
        )
        compiled = await compile_draft(self.space.registry, draft, models)
        row.retry_policy = (retry or RetryPolicy()).model_dump()
        row.use_inference = any(m.enabled and m.provider == row.provider_mode for m in models)
        # Serialize admission of different workflows for the four-run local ceiling.
        await self.db.execute(select(func.pg_advisory_xact_lock(192318074)))
        now = await clock(self.db)
        hosted = row.provider_mode == "groq"
        if hosted:
            # The advisory lock serializes admission across cold starts and owners.
            for expired in await self.db.scalars(
                select(Workflow)
                .where(
                    Workflow.provider_mode == "groq",
                    Workflow.state.in_(("QUEUED", "RUNNING", "CANCELLING")),
                    Workflow.deadline <= now,
                )
                .with_for_update()
            ):
                await Execution(self.db, expired.owner_id, expired.id).stop(
                    expired, now, "DEADLINE_EXCEEDED"
                )
            await self.db.flush()
            recent = (
                await self.db.scalars(
                    select(Workflow.queued_at)
                    .where(
                        Workflow.provider_mode == "groq",
                        Workflow.queued_at > now - timedelta(days=1),
                    )
                    .order_by(Workflow.queued_at.desc())
                    .limit(10)
                )
            ).all()
            blocked = await self.db.scalar(
                select(InferenceCall.id)
                .where(
                    InferenceCall.mode == "groq",
                    InferenceCall.error_code.in_(("PROVIDER_QUOTA", "USAGE_OVERRUN")),
                    InferenceCall.created_at > now - timedelta(days=1),
                )
                .limit(1)
            )
            if blocked or len(recent) >= 10:
                raise ServiceError(
                    429, "HOSTED_QUOTA", "Hosted execution paused for quota protection."
                )
            if recent and recent[0] and recent[0] > now - timedelta(seconds=120):
                raise ServiceError(
                    429, "HOSTED_INTERVAL", "Allow two minutes between hosted starts."
                )
        active = await self.db.scalar(
            select(func.count())
            .select_from(Workflow)
            .where(Workflow.state.in_(("QUEUED", "RUNNING", "CANCELLING")))
        )
        if active is not None and active >= (1 if hosted else 4):
            raise ServiceError(429, "RUN_CAPACITY", "Execution capacity reached.")
        now = await clock(self.db)
        row.dispatch_pool = self.pool
        row.queued_at = now
        row.deadline = now + timedelta(seconds=draft.limits.timeout_seconds)
        row.start_key = key
        row.start_digest = digest
        row.trace_id = trace
        row.collaboration = Grant(
            planner=compiled.coordinator,
            members=compiled.members,
            snapshot_id=compiled.snapshot,
            limits=Bounds(seconds=draft.limits.timeout_seconds),
            deadline=row.deadline,
        ).model_dump(mode="json")
        row.counts = {"PENDING": len(compiled.specs)}
        self.event(row, "workflow.validated", nodes=len(compiled.specs))
        self.transition(row, "QUEUED", now)
        for spec in compiled.specs.values():
            self.db.add(new_node(row, spec, len(compiled.graph.parents[spec.key])))
        await self.db.flush()
        for edge in draft.graph.edges:
            self.db.add(
                EdgeRow(
                    workflow_id=row.id,
                    parent_id=compiled.specs[edge.parent].id,
                    child_id=compiled.specs[edge.child].id,
                )
            )
        await self.db.flush()
        return row, True

    async def begin(self) -> tuple[int, datetime] | None:
        row = await self.lock()
        now = await clock(self.db)
        if row.state != "QUEUED" or not row.deadline:
            return None
        if now >= row.deadline:
            await self.stop(row, now, "DEADLINE_EXCEEDED")
            return None
        row.started_at = now
        self.transition(row, "RUNNING", now)
        for node in await self.db.scalars(
            select(NodeRow)
            .where(NodeRow.workflow_id == row.id, NodeRow.remaining == 0)
            .order_by(NodeRow.id)
        ):
            self.change(row, node, "READY", now)
        return Limits.model_validate(row.limits).concurrency, row.deadline

    async def promote(self, row: Workflow, now: datetime) -> datetime | None:
        """Called with the workflow locked. READY creates the usual outbox entry."""
        if (
            not row.counts.get("RETRY_WAIT")
            or row.state != "RUNNING"
            or not row.deadline
            or now >= row.deadline
        ):
            return None
        waiting = await self.db.scalars(
            select(NodeRow)
            .where(NodeRow.workflow_id == row.id, NodeRow.state == "RETRY_WAIT")
            .order_by(NodeRow.retry_at, NodeRow.id)
            .with_for_update()
        )
        for node in waiting:
            assert node.retry_at
            if node.retry_at > now:
                return node.retry_at
            self.change(row, node, "READY", now)
        return None

    async def claim(self, item: Ready, lease: Lease | None = None) -> Ticket:
        if bool(self.pool) != bool(lease):
            raise conflict()
        row = await self.lock()
        if (
            row.state != "RUNNING"
            or row.deadline is None
            or row.counts.get("RUNNING", 0) >= Limits.model_validate(row.limits).concurrency
        ):
            raise conflict()
        now = await clock(self.db)
        if now >= row.deadline:
            raise ServiceError(409, "DEADLINE_EXCEEDED", "Workflow expired.")
        # Fence stale heap items even if the caller accidentally delivers one twice.
        node = await self.db.scalar(
            update(NodeRow)
            .where(
                NodeRow.workflow_id == row.id,
                NodeRow.id == item.id,
                NodeRow.state == "READY",
                NodeRow.generation == item.generation,
                NodeRow.remaining == 0,
            )
            .values(started_at=now)
            .returning(NodeRow)
        )
        if not node:
            raise conflict()
        if item.generation > 1:
            previous_end = await self.db.scalar(
                select(Attempt.finished_at).where(
                    Attempt.task_id == node.id, Attempt.generation == item.generation - 1
                )
            )
            if not previous_end:
                raise conflict()
            self.event(
                row,
                "retry.started",
                task_id=str(node.id),
                generation=item.generation,
                wait_ms=round((now - previous_end).total_seconds() * 1000, 3),
            )
        spec = Spec.model_validate(node.spec)
        deadline = min(row.deadline, now + timedelta(seconds=spec.timeout))
        t = Ticket(
            row.id,
            row.owner_id,
            spec,
            uuid4(),
            deadline,
            item.generation,
            lease.worker if lease else None,
            row.use_inference and spec.role == Role.ANALYSIS,
        )
        until = min(deadline, now + timedelta(seconds=lease.seconds)) if lease else None
        if lease and until and node.ready_at:
            self.event(
                row,
                "lease.acquired",
                task_id=str(node.id),
                worker_id=str(lease.worker),
                instance_id=str(lease.instance),
                dispatch_id=str(lease.dispatch),
                attempt_id=str(t.attempt),
                generation=t.generation,
                stream_id=lease.stream,
                reclaimed=lease.reclaimed,
                lease_until=until.isoformat(),
                queue_ms=(now - node.ready_at).total_seconds() * 1000,
            )
        self.change(row, node, "RUNNING", now, attempt=t.attempt)
        self.db.add(
            Attempt(
                id=t.attempt,
                task_id=node.id,
                generation=item.generation,
                ordinal=item.generation,
                worker_id=t.worker,
                dispatch_id=lease.dispatch if lease else None,
                stream_id=lease.stream if lease else None,
                renewed_at=now if lease else None,
                lease_until=until,
                base_revision=row.context_revision if lease else None,
                state="RUNNING",
                started_at=now,
                deadline=deadline,
            )
        )
        return t

    async def current(self, row: Workflow, t: Ticket) -> tuple[NodeRow, Attempt]:
        node = await self.db.get(NodeRow, t.spec.id, with_for_update=True, populate_existing=True)
        attempt = await self.db.get(
            Attempt, t.attempt, with_for_update=True, populate_existing=True
        )
        if (
            row.state != "RUNNING"
            or not node
            or not attempt
            or node.state != "RUNNING"
            or node.workflow_id != row.id
            or attempt.task_id != node.id
            or attempt.state != "RUNNING"
            or node.generation != t.generation
            or attempt.generation != t.generation
            or attempt.deadline != t.deadline
            or attempt.worker_id != t.worker
            or (attempt.lease_until is not None and await clock(self.db) >= attempt.lease_until)
            or Spec.model_validate(node.spec) != t.spec
        ):
            raise conflict()
        return node, attempt

    async def prepare(self, t: Ticket) -> Invocation:
        row = await self.lock()
        await self.current(row, t)
        return await Exchange(self.space, row, t).prepare()

    async def children(self, row: Workflow, parent: UUID) -> list[NodeRow]:
        return list(
            await self.db.scalars(
                select(NodeRow)
                .join(EdgeRow, NodeRow.id == EdgeRow.child_id)
                .where(
                    EdgeRow.workflow_id == row.id,
                    EdgeRow.parent_id == parent,
                    NodeRow.state == "PENDING",
                )
                .order_by(NodeRow.id)
                .with_for_update(of=NodeRow)
            )
        )

    async def release(self, row: Workflow, node: NodeRow, now: datetime) -> None:
        # Visit only this parent's outgoing edges. The winning attempt can settle
        # once, hence each edge decrements the child's durable counter once.
        for child in await self.children(row, node.id):
            child.remaining -= 1
            if child.remaining == 0:
                self.change(row, child, "READY", now)

    async def skip(self, row: Workflow, node: NodeRow, now: datetime) -> None:
        blocked = deque([node.id])
        while blocked:
            for child in await self.children(row, blocked.popleft()):
                self.change(row, child, "SKIPPED", now, "DEPENDENCY_FAILED")
                blocked.append(child.id)

    async def extend(self, row: Workflow, t: Ticket, plan: Plan) -> None:
        grant = self.space.grant(row)
        request = t.spec.task.input
        if (
            not isinstance(request, PlanInput)
            or plan.expand != request.expand
            or t.spec.agent != grant.planner
            or t.spec.role != Role.PLANNER
            or t.spec.depth != 0
        ):
            raise deny()
        if not plan.expand:
            return
        if (
            row.generated_count
            or len(plan.expand) > grant.limits.max_tasks
            or grant.limits.max_depth < 1
        ):
            raise conflict()
        await self.current(row, t)
        needs = analysis_needs()
        picked = await self.space.registry.select(needs, members=grant.members)
        if not picked:
            raise deny()
        agent = await self.space.participant(grant, picked.agent_id)
        current = {
            n.node_key: n
            for n in await self.db.scalars(
                select(NodeRow)
                .where(NodeRow.workflow_id == row.id)
                .order_by(NodeRow.id)
                .with_for_update()
            )
        }
        nodes, edges = addition(
            Graph.model_validate(row.definition),
            t.spec.key,
            plan.expand,
            agent.id,
            {k for k, n in current.items() if n.state == "PENDING"},
            row.generated_count,
            1,
        )
        for n in nodes:
            spec = Spec(
                id=uuid5(t.spec.id, n.key),
                agent=agent.id,
                key=n.key,
                role=Role.ANALYSIS,
                priority=n.priority,
                depth=1,
                timeout=agent.config.timeout_seconds,
                task=Task(requirements=needs, input=analysis(n, grant.snapshot_id)),
            )
            child = new_node(row, spec, 0)
            current[n.key] = child
            self.db.add(child)
        await self.db.flush()
        for edge in edges:
            dest = current[edge.child]
            dest.remaining += 1
            self.db.add(
                EdgeRow(workflow_id=row.id, parent_id=current[edge.parent].id, child_id=dest.id)
            )
        row.generated_count += len(nodes)
        row.counts = {**row.counts, "PENDING": row.counts.get("PENDING", 0) + len(nodes)}
        self.event(
            row,
            "graph.expanded",
            task_id=str(t.spec.id),
            added=[n.key for n in nodes],
            edges=len(edges),
        )

    async def close(
        self, row: Workflow, attempt: Attempt, state: str, now: datetime, error: str | None
    ) -> None:
        # Success already has settled usage. Avoid autoflushing winner_id
        # before SUCCEEDED when another branch holds a reservation.
        if state != "SUCCEEDED":
            await revoke(self.db, row, attempt.id, now, error or "ATTEMPT_CLOSED")
        check(ATTEMPT_EDGES, attempt.state, state)
        attempt.state = state
        attempt.error_code = error
        if error:
            attempt.failure_class = "termination" if state == "CANCELLED" else classify(error)
        attempt.revision += 1
        attempt.finished_at = now

    async def abort_nodes(
        self, row: Workflow, now: datetime, reason: str, *, waiting_only: bool = False
    ) -> None:
        if self.pool:
            await self.db.execute(
                update(DispatchOutbox)
                .where(DispatchOutbox.workflow_id == row.id, DispatchOutbox.closed_at.is_(None))
                .values(closed_at=now)
            )
        states: tuple[str, ...] = ("PENDING", "READY", "RETRY_WAIT")
        if not waiting_only:
            states = (*states, "RUNNING")
        nodes = await self.db.scalars(
            select(NodeRow)
            .where(NodeRow.workflow_id == row.id, NodeRow.state.in_(states))
            .order_by(NodeRow.id)
            .with_for_update()
        )
        for node in nodes:
            identifier = None
            if node.state == "RUNNING":
                attempt = (
                    await self.db.scalars(
                        select(Attempt)
                        .where(Attempt.task_id == node.id, Attempt.state == "RUNNING")
                        .with_for_update()
                    )
                ).one()
                await self.close(row, attempt, "CANCELLED", now, reason)
                identifier = attempt.id
            self.change(row, node, "CANCELLED", now, reason, identifier)

    async def stop(self, row: Workflow, now: datetime, reason: str) -> None:
        if row.state in TERMINAL:
            return
        cancelling = row.state == "CANCELLING"
        reason = "OWNER_CANCELLED" if cancelling else reason
        await self.abort_nodes(row, now, reason)
        self.transition(row, "CANCELLED" if cancelling else "FAILED", now, reason)

    async def cancel(self, trace: UUID) -> Workflow:
        row = await self.lock()
        if row.state in ("CANCELLING", "CANCELLED"):
            return row
        now = await clock(self.db)
        row.dispatch_pool = self.pool
        row.trace_id = row.trace_id or trace
        self.transition(row, "CANCELLING", now)
        row.cancel_requested_at = now
        await self.abort_nodes(row, now, "OWNER_CANCELLED", waiting_only=True)
        return row

    async def settle(
        self, t: Ticket, inv: Invocation | None, output: Output | None, error: str | None
    ) -> None:
        row = await self.lock()
        node, attempt = await self.current(row, t)
        now = await clock(self.db)
        if row.deadline is None or now >= row.deadline:
            await self.stop(row, now, "DEADLINE_EXCEEDED")
            return
        if now >= t.deadline:
            error = "TASK_TIMEOUT"
        if not error and output is not None and inv and inv.ticket == t:
            if row.use_inference and t.spec.role == Role.ANALYSIS:
                accepted = await self.db.scalar(
                    select(InferenceCall.output_digest).where(
                        InferenceCall.attempt_id == t.attempt,
                        InferenceCall.state.in_(("SUCCEEDED", "HIT")),
                    )
                )
                if not isinstance(output, Analysis) or accepted != fingerprint(output):
                    raise ServiceError(
                        409, "UNBOUND_RESULT", "Analysis does not match its inference."
                    )
            if isinstance(output, Plan):
                await self.extend(row, t, output)
            exchange = Exchange(self.space, row, t)
            result = await exchange.publish(inv, output)
            now = await clock(self.db)
            if attempt.lease_until and now >= attempt.lease_until:
                raise conflict()
            if now >= t.deadline:
                # Roll the patch and receipts back. A fresh transaction resolves
                # workflow expiry before marking the task timed out.
                raise ServiceError(409, "TASK_TIMEOUT", "Completion missed its deadline.")
            node.result = result.model_dump(mode="json")
            node.result_digest = hashlib.sha256(canonical(result)).hexdigest()
            node.winner_id = attempt.id
            if isinstance(output, Report):
                row.result = output.model_dump(mode="json")
            await self.close(row, attempt, "SUCCEEDED", now, None)
            self.change(row, node, "SUCCEEDED", now, attempt=t.attempt)
            await self.release(row, node, now)
        else:
            error = error or "INVALID_RESULT"
            if inv and error != "TASK_TIMEOUT":
                try:
                    await Exchange(self.space, row, t).send(
                        "agent.failure", Failure(code="AGENT_FAILURE"), inv.last
                    )
                except ServiceError:
                    row = await self.lock()
            await self.fail(
                row, node, attempt, now, "TIMED_OUT" if error == "TASK_TIMEOUT" else "FAILED", error
            )
            return
        self.finish(row, now)

    async def fail(
        self, row: Workflow, node: NodeRow, attempt: Attempt, now: datetime, state: str, error: str
    ) -> None:
        # A worker or supervisor may disappear after a definitive rejection
        # was recorded, but before it reported failure. Honor that decision.
        if state == "LOST" and row.use_inference:
            recorded = await self.db.scalar(
                select(InferenceCall.error_code)
                .where(InferenceCall.attempt_id == attempt.id)
                .order_by(InferenceCall.try_no.desc())
                .limit(1)
            )
            if recorded and recorded not in ("PROVIDER_UNAVAILABLE", "INFERENCE_BUSY"):
                error = recorded
        await self.close(row, attempt, state, now, error)
        assert row.deadline
        policy = RetryPolicy.model_validate(row.retry_policy)
        due, reason = policy.schedule(
            error,
            attempt.ordinal,
            now,
            row.deadline,
            budget_exhausted=row.use_inference
            and node.spec["role"] == Role.ANALYSIS
            and row.tokens_used >= row.limits["token_budget"],
        )
        facts = dict(
            task_id=str(node.id),
            attempt_id=str(attempt.id),
            generation=node.generation,
            failure_class=attempt.failure_class,
            error_code=error,
        )
        if state == "LOST" and attempt.worker_id:
            self.event(
                row,
                "lease.expired",
                **facts,
                worker_id=str(attempt.worker_id),
                dispatch_id=str(attempt.dispatch_id),
                reassigned=due is not None,
            )
        if due is not None:
            node.retry_at = due
            self.change(row, node, "RETRY_WAIT", now, error, attempt.id)
            self.event(
                row,
                "retry.scheduled",
                **facts,
                due_at=due.isoformat(),
                delay_ms=round((due - now).total_seconds() * 1000, 3),
            )
            if due <= now:
                self.change(row, node, "READY", now)
            return
        attempt.stop_reason = reason
        self.event(row, "task.dead_lettered", **facts, reason=reason)
        self.change(row, node, "FAILED", now, error, attempt.id)
        await self.skip(row, node, now)
        if row.failure_policy == "fail_fast":
            await self.stop(row, now, error)
        else:
            self.finish(row, now)

    def finish(self, row: Workflow, now: datetime) -> None:
        if not any(row.counts.get(k) for k in ("PENDING", "READY", "RUNNING", "RETRY_WAIT")):
            if row.counts.get("FAILED"):
                self.transition(row, "FAILED", now, "TASK_FAILED")
            else:
                self.transition(row, "COMPLETED", now)
