from datetime import UTC, datetime, timedelta
from uuid import uuid4

from inferencegrid.config import Settings
from inferencegrid.distributed.streams import Dispatch, Streams


async def test_real_consumer_group(settings: Settings) -> None:
    stream = Streams(settings.model_copy(update={"pool_name": uuid4().hex}))
    now = datetime.now(UTC)
    msg = Dispatch.model_validate(
        dict(
            dispatch_id=uuid4(),
            workflow_id=uuid4(),
            task_id=uuid4(),
            generation=1,
            correlation_id=uuid4(),
            protocol="1.0",
            created_at=now,
            deadline=now + timedelta(seconds=5),
            required=["workflow.plan"],
        )
    )
    try:
        identifier = await stream.publish(msg)
        await stream.ensure()
        await stream.ensure()
        assert await stream.health() == {"backlog": 1, "pending": 0}
        first = await stream.read("one")
        assert first and first.stream_id == identifier and first.dispatch == msg
        assert await stream.health() == {"backlog": 0, "pending": 1}
        second = await stream.reclaim("two", 0)
        assert second and second.reclaimed and second.dispatch == msg
        await stream.acknowledge(identifier)
        await stream.acknowledge(identifier)
        assert await stream.health() == {"backlog": 0, "pending": 0}
        await stream.client.xadd(stream.key, {"dispatch": "bad"})
        malformed = await stream.read("two")
        assert malformed and malformed.dispatch is None
        await stream.acknowledge(malformed.stream_id)
        assert await stream.read("one", 10) is None
    finally:
        await stream.close()
