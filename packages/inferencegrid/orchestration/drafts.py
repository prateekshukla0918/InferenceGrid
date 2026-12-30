import hashlib
import json
from datetime import datetime
from uuid import UUID

from itsdangerous import BadData, URLSafeSerializer
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from inferencegrid.errors import ServiceError
from inferencegrid.observability.logging import correlation_id
from inferencegrid.persistence.drafts import DraftStore
from inferencegrid.persistence.models import ExecutionEvent, Workflow

from .contracts import Draft, DraftPatch
from .lifecycle import WorkflowState, require_draft


class Drafts:
    def __init__(self, db: AsyncSession, owner: UUID, key: str):
        self.db = db
        self.owner = owner
        self.store = DraftStore(db, owner)
        self.cursors = URLSafeSerializer(
            key, salt="inferencegrid.history.v1", signer_kwargs={"digest_method": hashlib.sha256}
        )

    def record(self, draft: Workflow, kind: str) -> None:
        self.db.add(
            ExecutionEvent(
                workflow_id=draft.id,
                seq=draft.event_seq,
                kind=kind,
                correlation_id=correlation_id.get(),
            )
        )

    async def create(self, body: Draft, key: str) -> tuple[Workflow, bool]:
        # Keep creation keys replayable for drafts written before these limits existed.
        identity = body.model_dump(mode="json")
        if body.limits.concurrency == 2:
            identity["limits"].pop("concurrency")
        for item in identity["graph"]["nodes"]:
            if item["timeout_seconds"] == 120:
                item.pop("timeout_seconds")
        canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        # The unique owner/key pair serializes concurrent first use. A replay must
        # never overwrite later edits, even when the original request body matches.
        row = await self.db.scalar(
            insert(Workflow)
            .values(
                owner_id=self.owner,
                name=body.name,
                definition=body.graph.model_dump(mode="json"),
                provider_mode=body.provider_mode,
                failure_policy=body.failure_policy,
                limits=body.limits.model_dump(),
                state=WorkflowState.CREATED.value,
                create_key=key,
                create_digest=digest,
            )
            .on_conflict_do_nothing(constraint="uq_workflow_create")
            .returning(Workflow)
        )
        if row is not None:
            self.record(row, "workflow.created")
            return row, True
        existing = await self.store.by_key(key)
        if not existing or existing.create_digest != digest:
            raise ServiceError(409, "IDEMPOTENCY_CONFLICT", "Creation key already used.")
        return existing, False

    async def get(self, workflow_id: UUID, *, lock: bool = False) -> Workflow:
        row = await self.store.by_id(workflow_id, lock=lock)
        if row is None:
            raise ServiceError(404, "NOT_FOUND", "Workflow not found.")
        return row

    async def writable(self, workflow_id: UUID, etag: str) -> Workflow:
        row = await self.get(workflow_id, lock=True)
        require_draft(row.state)
        if etag != f'"{row.revision}"':
            raise ServiceError(412, "STALE_REVISION", "Refresh the draft before changing it.")
        return row

    async def update(self, workflow_id: UUID, etag: str, patch: DraftPatch) -> Workflow:
        row = await self.writable(workflow_id, etag)
        if patch.name is not None:
            row.name = patch.name
        if patch.graph is not None:
            row.definition = patch.graph.model_dump(mode="json")
        if patch.limits is not None:
            row.limits = patch.limits.model_dump()
        if patch.provider_mode is not None:
            row.provider_mode = patch.provider_mode
        if patch.failure_policy is not None:
            row.failure_policy = patch.failure_policy
        row.revision += 1
        row.event_seq += 1
        self.record(row, "workflow.updated")
        return row

    async def delete(self, workflow_id: UUID, etag: str) -> None:
        await self.db.delete(await self.writable(workflow_id, etag))

    async def page(
        self, limit: int, cursor: str | None, state: str | None
    ) -> tuple[list[Workflow], str | None]:
        after = None
        if cursor is not None:
            try:
                account, selected, timestamp, identifier = self.cursors.loads(cursor)
                if account != str(self.owner) or selected != state:
                    raise ValueError
                after = (datetime.fromisoformat(timestamp), UUID(identifier))
            except (BadData, ValueError, TypeError):
                raise ServiceError(400, "INVALID_CURSOR", "Invalid history cursor.") from None
        rows = await self.store.page(limit, after, state)
        if len(rows) <= limit:
            return rows, None
        last = rows[limit - 1]
        token = self.cursors.dumps(
            [str(self.owner), state, last.created_at.isoformat(), str(last.id)]
        )
        return rows[:limit], token
