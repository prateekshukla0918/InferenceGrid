import secrets
from uuid import uuid4

import pytest
from inferencegrid.config import Settings, load_settings
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.contracts import DraftPatch, Graph
from inferencegrid.orchestration.lifecycle import WorkflowState, require_draft
from pydantic import ValidationError

from apps.api.throttle import Throttle


@pytest.mark.parametrize("state", list(WorkflowState))
def test_only_created_is_writable(state: WorkflowState) -> None:
    if state == WorkflowState.CREATED:
        require_draft(state)
    else:
        with pytest.raises(ServiceError) as exc:
            require_draft(state)
        assert exc.value.code == "INVALID_TRANSITION"


def test_production_cannot_inherit_local_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_ENV", "production")
    monkeypatch.delenv("IG_SESSION_SECRET", raising=False)
    with pytest.raises(ValidationError):
        load_settings()


def test_production_origin_and_cookie() -> None:
    values = {
        "env": "production",
        "database_url": "postgresql+psycopg:///app",
        "session_secret": secrets.token_urlsafe(48),
    }
    with pytest.raises(ValidationError):
        Settings.model_validate({**values, "allowed_origins": ["http://example.org"]})
    settings = Settings.model_validate({**values, "allowed_origins": ["https://example.org"]})
    assert settings.secure_cookie


def test_test_configuration_refuses_development_database() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(
            {
                "env": "test",
                "database_url": "postgresql+psycopg:///inferencegrid_dev",
                "session_secret": secrets.token_urlsafe(48),
            }
        )


def test_reference_validation() -> None:
    node = {"key": "a", "agent_id": uuid4(), "capability": "demo", "input": {}, "priority": 1}
    for nodes, edges in [
        ([node, node], []),
        ([node], [{"parent": "a", "child": "b"}]),
        ([node], [{"parent": "a", "child": "a"}]),
        ([{**node, "input": {"snapshot_id": "../file"}}], []),
    ]:
        with pytest.raises(ValidationError):
            Graph.model_validate({"nodes": nodes, "edges": edges})
    for patch in ({}, {"name": None}, {"state": "RUNNING"}):
        with pytest.raises(ValidationError):
            DraftPatch.model_validate(patch)


def test_rate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apps.api.throttle.monotonic", lambda: 60)
    limiter = Throttle()
    limiter.check("user", "a", 1)
    with pytest.raises(ServiceError) as error:
        limiter.check("user", "a", 1)
    assert error.value.status == 429
    limiter.check("user", "b", 1)
    monkeypatch.setattr("apps.api.throttle.monotonic", lambda: 120)
    limiter.check("user", "a", 1)


def test_production_boundaries() -> None:
    from apps.api.factory import create_app

    key = secrets.token_urlsafe(48)
    base: dict[str, object] = dict(
        env="production",
        allowed_origins=["https://demo.example.org"],
        session_secret=key,
        database_url="postgresql+psycopg:///app",
        execution_backend="distributed",
        redis_url="unix:///run/ig/redis.sock",
        worker_secret=secrets.token_urlsafe(48),
    )
    cfg = Settings.model_validate(base)
    assert create_app(cfg).openapi_url is None and not cfg.allow_registration
    cases: list[dict[str, object]] = [
        dict(session_secret="x" * 48),
        dict(worker_secret=key),
        dict(worker_secret=None),
        dict(redis_url=None),
        dict(bind_host="0.0.0.0"),
        dict(log_level="DEBUG"),
        dict(allowed_origins=["https://localhost"]),
        dict(database_url="postgresql+psycopg:///inferencegrid_dev"),
        dict(database_url="postgresql+psycopg://db.example.org/app"),
    ]
    for invalid in cases:
        with pytest.raises(ValidationError):
            Settings.model_validate({**base, **invalid})
