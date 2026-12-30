import pytest
from inferencegrid.config import Settings

from apps.demos.demo import CASES, demonstrate


@pytest.mark.parametrize("scenario", [*CASES, "received", "committed"])
async def test_real_worker_processes(settings: Settings, scenario: str) -> None:
    assert (await demonstrate(settings, scenario))["workflow"]
