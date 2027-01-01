"""Single control-plane generation gate. No database lock crosses provider I/O."""

import asyncio
from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import UUID

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from inferencegrid.agents.delegation import approved_files
from inferencegrid.config import Settings
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.exchange import Exchange, Ticket
from inferencegrid.orchestration.execution import Execution, clock, conflict
from inferencegrid.persistence.models import InferenceCache as Cache
from inferencegrid.persistence.models import InferenceCall as Call
from inferencegrid.persistence.models import (
    Worker,
    Workflow,
)
from inferencegrid.protocols.agents import AnalysisInput

from .analysis import DEFAULT_CLAIM, cache_key, fingerprint, project, render, validate
from .catalog import Model, health, route
from .ledger import admit, reconcile
from .provider import (
    GROQ_OUTPUT,
    MAX_OUTPUT,
    FixtureAdapter,
    GroqAdapter,
    InferenceRequest,
    OllamaAdapter,
    ProviderError,
    Suggestion,
    infer,
)


def failure(code: str) -> ServiceError:
    return ServiceError(409, code, "Inference could not complete.")


class Engine:
    def __init__(
        self,
        cfg: Settings,
        sessions: async_sessionmaker[AsyncSession],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.cfg, self.sessions = cfg, sessions
        self.http = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{cfg.ollama_port}", trust_env=False, transport=transport
        )
        self.slot = asyncio.Lock()
        self.quarantined: set[str] = set()

    async def statuses(self, models: tuple[Model, ...]) -> dict[str, str]:
        try:
            async with asyncio.timeout(3):
                status = await health(models, self.http)
        except TimeoutError:
            status = {m.name: "unavailable" for m in models}
        for m in models:
            if m.version in self.quarantined:
                status[m.name] = "quarantined"
        return status

    async def authority(self, db: AsyncSession, t: Ticket) -> Workflow:
        store = Execution(db, t.owner, t.workflow, self.cfg.pool if t.worker else None)
        row = await store.lock()
        await store.current(row, t)
        now = await clock(db)
        if not row.use_inference or not row.deadline or min(t.deadline, row.deadline) <= now:
            raise conflict()
        if t.worker:
            w = await db.get(Worker, t.worker)
            if (
                not w
                or w.pool != row.dispatch_pool
                or w.state in ("OFFLINE", "STALE")
                or w.heartbeat_at <= now - timedelta(seconds=self.cfg.stale_seconds)
            ):
                raise conflict()
        return row

    async def generate(self, t: Ticket) -> Suggestion:
        body = t.spec.task.input
        if not isinstance(body, AnalysisInput):
            raise conflict()
        async with self.sessions.begin() as db:
            row = await self.authority(db, t)
            mode = row.provider_mode
            space = Execution(db, t.owner, t.workflow, row.dispatch_pool).space
            agent, _ = await Exchange(space, row, t).inputs()
        files = await approved_files(agent, t.spec.task)
        models = tuple(m for m in self.cfg.models if m.provider == mode)
        # One shared API gate across all local and remote callers. The partial
        # unique DB index also rejects competing reservations after a restart.
        async with self.slot:
            excluded = None
            for number in (1, 2):
                remaining = (t.deadline - datetime.now(UTC)).total_seconds()
                if remaining <= 0:
                    raise conflict()
                req = render(body, files, min(self.cfg.inference_timeout, remaining))
                assert req.capability != "fixture.echo"
                statuses = await self.statuses(models)
                model, reasons = route(
                    models,
                    statuses,
                    mode=mode,
                    capability=req.capability,
                    minimum=len(req.text.encode()) + MAX_OUTPUT + 8,
                    memory_mib=self.cfg.inference_memory_mib,
                    policy=self.cfg.inference_policy,
                    excluded=excluded,
                )
                eligible = self.cfg.inference_cache_seconds and body.claim == DEFAULT_CLAIM
                key = (
                    cache_key(
                        body,
                        model,
                        req,
                        self.cfg.inference_policy,
                        self.cfg.inference_cache_seconds,
                    )
                    if model and eligible
                    else None
                )
                reservation = await self.reserve(t, body, files, number, model, req, reasons, key)
                if isinstance(reservation, Suggestion):
                    return reservation
                assert model
                answer, error = await self.invoke(t, body, files, reservation, model, req, key)
                if not error and answer:
                    return answer
                if (
                    number == 2
                    or error not in ("PROVIDER_UNAVAILABLE", "PROVIDER_TIMEOUT")
                    or not any(
                        m.version != model.version and reasons.get(m.name) == "eligible"
                        for m in models
                    )
                ):
                    raise failure(error or "PROVIDER_FAILURE")
                excluded = model.version
        raise failure("NO_ELIGIBLE_MODEL")

    async def reserve(
        self,
        t: Ticket,
        body: AnalysisInput,
        files: dict[str, bytes],
        number: int,
        model: Model | None,
        req: InferenceRequest,
        reasons: dict[str, str],
        key: str | None,
    ) -> UUID | Suggestion:
        async with self.sessions.begin() as db:
            row = await self.authority(db, t)
            if await db.scalar(
                select(Call.id).where(Call.attempt_id == t.attempt, Call.try_no == number)
            ):
                raise conflict()
            now = await clock(db)
            call = Call(
                workflow_id=t.workflow,
                attempt_id=t.attempt,
                try_no=number,
                mode=row.provider_mode,
                capability=req.capability,
                model=model.name if model else None,
                version=model.version if model else None,
                policy=self.cfg.inference_policy,
                routing=reasons,
                state="REJECTED",
                cache_status="MISS" if key else "BYPASS",
                reserved=0,
                charged=0,
                usage="none",
                latency_ms=0,
                created_at=now,
                finished_at=now,
            )
            db.add(call)
            if key:
                hit = await db.get(Cache, (t.owner, key))
                if hit and hit.expires_at > now:
                    try:
                        cached = validate(body, hit.value)
                    except ValueError:
                        await db.delete(hit)
                    else:
                        call.state = call.cache_status = "HIT"
                        call.output_digest = fingerprint(project(body, files, t.workflow, cached))
                        await db.flush()
                        await self.authority(db, t)
                        return cached
            if model is None:
                call.error_code = (
                    "PROVIDER_UNAVAILABLE"
                    if "unavailable" in reasons.values()
                    else "NO_ELIGIBLE_MODEL"
                )
            elif await db.scalar(select(Call.id).where(Call.state == "RESERVED")):
                call.error_code = "INFERENCE_BUSY"
            elif not admit(
                row, call, model.context + (GROQ_OUTPUT if model.provider == "groq" else MAX_OUTPUT)
            ):
                # Reserve the whole provider window plus the hard output
                # limit. No dependence on a guessed characters/token ratio.
                call.error_code = "TOKEN_BUDGET"
            else:
                call.finished_at = None
            await db.flush()
            identifier = call.id
        if call.error_code:
            raise failure(call.error_code)
        return identifier

    async def invoke(
        self,
        t: Ticket,
        body: AnalysisInput,
        files: dict[str, bytes],
        identifier: UUID,
        model: Model,
        req: InferenceRequest,
        key: str | None,
    ) -> tuple[Suggestion | None, str | None]:
        adapter: GroqAdapter | FixtureAdapter | OllamaAdapter
        if model.provider == "groq":
            assert self.cfg.groq_key
            adapter = GroqAdapter(self.cfg.groq_key, self.http)
        elif model.provider == "test":
            adapter = FixtureAdapter()
        else:
            adapter = OllamaAdapter(model, self.http)
        started = perf_counter()
        answer = None
        response = None
        error = None
        try:
            seconds = min(req.timeout_seconds, (t.deadline - datetime.now(UTC)).total_seconds())
            if seconds <= 0:
                raise conflict()
            response = await infer(adapter, req.model_copy(update={"timeout_seconds": seconds}))
            if (
                model.provider == "ollama"
                and (await self.statuses((model,)))[model.name] != "healthy"
            ):
                raise ProviderError("MODEL_CHANGED")
            answer = validate(body, response.text)
        except ProviderError as exc:
            error = str(exc)
        except ValueError:
            error = "INVALID_RESPONSE"
        latency = int((perf_counter() - started) * 1000)
        async with self.sessions.begin() as db:
            # Only the API can account and populate the cache. An
            # expired attempt is charged separately by the closer.
            row = await self.authority(db, t)
            saved = await db.get(Call, identifier, with_for_update=True)
            if not saved or saved.state != "RESERVED":
                raise conflict()
            now = await clock(db)
            saved.latency_ms = latency
            reconcile(row, saved, now, response, error)
            error = saved.error_code
            if error == "USAGE_OVERRUN":
                self.quarantined.add(model.version)
            if not error and answer:
                saved.output_digest = fingerprint(project(body, files, t.workflow, answer))
                if key:
                    await db.execute(delete(Cache).where(Cache.expires_at <= now))
                    values = dict(
                        value=answer.model_dump_json(),
                        expires_at=now + timedelta(seconds=self.cfg.inference_cache_seconds),
                    )
                    await db.execute(
                        insert(Cache)
                        .values(owner_id=t.owner, key=key, **values)
                        .on_conflict_do_update(
                            index_elements=[Cache.owner_id, Cache.key], set_=values
                        )
                    )
            await db.flush()
            await self.authority(db, t)
        return answer, error
