"""One process incarnation per registration. No database access."""

import argparse
import asyncio
import json
import os
import signal
from contextlib import suppress
from uuid import UUID, uuid4

import httpx
from inferencegrid.agents.builtins import instantiate
from inferencegrid.agents.catalog import Contract, Skill
from inferencegrid.config import ClusterSettings
from inferencegrid.distributed.protocol import (
    Claim,
    Completion,
    Decision,
    Fence,
    Heartbeat,
    Registration,
    Renewed,
    Session,
    Work,
)
from inferencegrid.distributed.streams import Delivery, Streams
from inferencegrid.inference.provider import Suggestion
from redis.exceptions import RedisError


class WorkerProcess:
    def __init__(self, cfg: ClusterSettings, name: str):
        self.cfg = cfg
        self.name = name
        self.instance = uuid4()
        self.stream = Streams(cfg)
        self.stop = asyncio.Event()
        self.active: dict[UUID, tuple[Fence, asyncio.Task[None]]] = {}
        self.http = httpx.AsyncClient(
            base_url=cfg.worker_api + "/api/v1/internal/workers", timeout=3, trust_env=False
        )

    def log(self, event: str, delivery: Delivery | None = None, fence: Fence | None = None) -> None:
        message = delivery.dispatch if delivery else None
        print(
            json.dumps(
                dict(
                    event=event,
                    worker_id=str(self.identity.worker_id),
                    instance_id=str(self.instance),
                    workflow_id=str(message.workflow_id) if message else None,
                    task_id=str(message.task_id) if message else None,
                    dispatch_id=str(message.dispatch_id) if message else None,
                    correlation_id=str(message.correlation_id) if message else None,
                    generation=message.generation if message else None,
                    attempt_id=str(fence.attempt_id) if fence else None,
                    stream_id=delivery.stream_id if delivery else None,
                    reclaimed=delivery.reclaimed if delivery else False,
                )
            ),
            flush=True,
        )

    async def join(self) -> None:
        await self.stream.ensure()
        registration = Registration(
            instance_id=self.instance,
            name=self.name,
            capacity=self.cfg.worker_slots,
            capabilities=tuple(Skill),
            pool=self.cfg.pool,
        )
        url = self.cfg.worker_api + "/api/v1/internal/workers"
        response = await self.http.post(
            url,
            headers={"Authorization": "Bearer " + self.cfg.credential()},
            json=registration.model_dump(mode="json"),
        )
        self.identity = Session.model_validate_json(response.raise_for_status().content)
        self.http.headers.update(
            {
                "Authorization": "Bearer " + self.identity.token,
                "X-Worker-Instance": str(self.instance),
            }
        )
        self.log("registered")

    async def post(self, route: str, body: Contract) -> bytes:
        response = await self.http.post(
            f"{self.identity.worker_id}/{route}",
            json=body.model_dump(mode="json"),
            timeout=125 if route == "infer" else 3,
        )
        if response.status_code == 403:
            self.stop.set()
        return response.raise_for_status().content

    async def pulse(self, body: Heartbeat) -> Renewed:
        return Renewed.model_validate_json(await self.post("heartbeat", body))

    async def monitor(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.heartbeat_seconds)
            reported = self.active.copy()
            try:
                reply = await self.pulse(
                    Heartbeat(
                        active=tuple(f for f, _ in reported.values()),
                        mode="drain" if self.stop.is_set() else "active",
                    )
                )
            except httpx.HTTPError:
                self.log("heartbeat_unavailable")
                if self.stop.is_set():
                    for _, task in reported.values():
                        task.cancel()
                    return
                continue
            for identifier, (_, task) in reported.items():
                if identifier not in reply.authorized:
                    task.cancel()

    async def checkpoint(self, stage: str) -> None:
        """Process-level test probes override this hook without changing authority."""

    async def execute(self, delivery: Delivery, work: Work) -> None:
        try:
            reply = await self.pulse(Heartbeat(active=(work.fence,)))
            if work.fence.attempt_id not in reply.authorized:
                return
            await self.checkpoint("executing")
            failure = None
            try:
                answer = (
                    Suggestion.model_validate_json(await self.post("infer", work.fence))
                    if work.inference
                    else None
                )
                output = await instantiate(work.agent, answer).receive(work.task, work)
            except (ConnectionError, httpx.TransportError):
                failure = "NETWORK_FAILURE"
                output = None
            except Exception:
                output = None
            decision = Decision.model_validate_json(
                await self.post(
                    "finish", Completion(fence=work.fence, output=output, failure=failure)
                )
            )
            if decision.action == "ack":
                self.active.pop(work.fence.attempt_id, None)
                await self.checkpoint("committed")
                await self.stream.acknowledge(delivery.stream_id)
                self.log("acknowledged", delivery, work.fence)
        finally:
            self.active.pop(work.fence.attempt_id, None)

    async def deliver(self, delivery: Delivery) -> None:
        if not delivery.dispatch:
            self.log("malformed", delivery)
            await self.stream.acknowledge(delivery.stream_id)
            return
        await self.checkpoint("received")
        if self.stop.is_set():
            return
        decision = Decision.model_validate_json(
            await self.post(
                "claim",
                Claim(
                    message=delivery.dispatch,
                    stream_id=delivery.stream_id,
                    reclaimed=delivery.reclaimed,
                ),
            )
        )
        self.log(decision.action, delivery, decision.work.fence if decision.work else None)
        if decision.action == "ack":
            await self.stream.acknowledge(delivery.stream_id)
        elif decision.work:
            work = decision.work
            task = asyncio.create_task(self.execute(delivery, work))
            self.active[work.fence.attempt_id] = (work.fence, task)
            try:
                await task
            except asyncio.CancelledError:
                self.log("revoked", delivery, work.fence)
                current = asyncio.current_task()
                if current and current.cancelling():
                    raise

    async def slot(self) -> None:
        consumer = str(self.instance)
        while not self.stop.is_set():
            try:
                delivery = await self.stream.reclaim(consumer, int(1000 * self.cfg.lease_seconds))
                if not delivery:
                    delivery = await self.stream.read(consumer)
                if delivery and not self.stop.is_set():
                    await self.deliver(delivery)
            except (RedisError, OSError, httpx.HTTPError, ValueError):
                # Keep ambiguous outcomes pending for authoritative inspection.
                self.log("transport_error")
                await asyncio.sleep(0.2)
                with suppress(RedisError, OSError):
                    await self.stream.ensure()

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.stop.set)
        async with self.http:
            try:
                await self.join()
                monitor = asyncio.create_task(self.monitor())
                try:
                    await asyncio.gather(*(self.slot() for _ in range(self.cfg.worker_slots)))
                finally:
                    monitor.cancel()
                    with suppress(asyncio.CancelledError):
                        await monitor
                    with suppress(httpx.HTTPError):
                        await self.pulse(Heartbeat(mode="offline"))
            finally:
                await self.stream.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="worker-" + uuid4().hex[:12])
    env = os.environ.get("IG_ENV", "development")
    cfg = ClusterSettings(_env_file={"development": ".env", "test": ".env.test"}.get(env))
    if cfg.env != env:
        parser.error("Select a matching environment with IG_ENV")
    if cfg.execution_backend != "distributed":
        parser.error("Set IG_EXECUTION_BACKEND=distributed")
    try:
        asyncio.run(WorkerProcess(cfg, parser.parse_args().name).run())
    except (httpx.HTTPError, RedisError, OSError, ValueError):
        raise SystemExit("Worker could not start. Check API, broker and registration.") from None


if __name__ == "__main__":
    main()
