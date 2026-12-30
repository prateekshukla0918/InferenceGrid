from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from inferencegrid.config import ClusterSettings
from inferencegrid.distributed.streams import Dispatch


def test_dispatch_contract() -> None:
    now = datetime.now(UTC)
    message = Dispatch.model_validate(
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
    assert Dispatch.model_validate_json(message.model_dump_json(), strict=True) == message
    cases: list[dict[str, object]] = [
        dict(generation=True),
        dict(deadline=now),
        dict(protocol="2"),
        dict(required=[]),
        dict(prompt="private"),
    ]
    for bad in cases:
        with pytest.raises(ValueError):
            Dispatch.model_validate({**message.model_dump(), **bad})


@pytest.mark.parametrize(
    "field,value",
    [
        ("worker_api", "http://example.com"),
        ("redis_url", "redis://0.0.0.0"),
        ("stale_seconds", 60),
        ("worker_slots", 5),
    ],
)
def test_cluster_limits(field: str, value: object) -> None:
    with pytest.raises(ValueError):
        ClusterSettings.model_validate({field: value})
