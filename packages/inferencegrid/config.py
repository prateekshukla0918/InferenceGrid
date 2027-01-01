"""Validated control-plane configuration. Never log the source environment."""

import os
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from inferencegrid.inference.catalog import Model, Policy
from inferencegrid.orchestration.retry import RetryPolicy


def production_secret(value: str) -> None:
    if not value.isascii() or not value.isprintable() or " " in value or len(set(value)) < 12:
        raise ValueError("Use an independent randomly generated secret")


class ClusterSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IG_", extra="ignore", hide_input_in_errors=True, frozen=True
    )
    env: Literal["development", "test", "production"] = "development"
    execution_backend: Literal["local", "distributed", "serverless"] = "local"
    redis_url: SecretStr | None = None
    pool_name: str = Field(default="default", pattern=r"^[a-z0-9_-]{1,40}$")
    worker_secret: SecretStr | None = None
    worker_api: str = "http://127.0.0.1:8000"
    worker_slots: int = Field(1, ge=1, le=4)
    global_slots: int = Field(4, ge=1, le=16)
    max_backlog: int = Field(16, ge=1, le=256)
    max_pending: int = Field(8, ge=1, le=128)
    heartbeat_seconds: float = Field(1, ge=0.1, le=10)
    stale_seconds: float = Field(3, ge=0.3, le=30)
    lease_seconds: float = Field(6, ge=0.5, le=60)
    reconcile_seconds: float = Field(10, ge=0.5, le=120)
    reassignments: int = Field(1, ge=0, le=2)

    @property
    def pool(self) -> str:
        return f"ig:{self.env}:{self.pool_name}"

    @property
    def directory(self) -> Path:
        return Path(".local").resolve() / f"redis-{self.env}"

    def broker(self) -> str:
        if self.redis_url and self.redis_url.get_secret_value():
            return self.redis_url.get_secret_value()
        return f"unix://{self.directory}/redis.sock"

    def credential(self) -> str:
        if self.worker_secret and self.worker_secret.get_secret_value():
            key = self.worker_secret.get_secret_value()
        elif self.env != "production":
            key = (self.directory / "worker.key").read_text().strip()
        else:
            raise ValueError("Missing internal worker credential")
        if len(key) < 32 or not key.isascii():
            raise ValueError("Invalid internal worker credential")
        return key

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if not self.heartbeat_seconds < self.stale_seconds < self.lease_seconds:
            raise ValueError("Expected heartbeat < stale threshold < lease")
        url = urlsplit(self.worker_api)
        if (
            url.scheme != "http"
            or url.hostname not in ("localhost", "127.0.0.1", "::1")
            or url.username
            or url.password
        ):
            raise ValueError("Worker API must use local loopback")
        if self.env == "production" and self.execution_backend == "distributed":
            production_secret(self.credential())
            if not self.redis_url or not self.redis_url.get_secret_value():
                raise ValueError("Explicit private production Redis URL required")
        broker = urlsplit(self.broker())
        if broker.scheme != "unix" and (
            broker.scheme != "redis" or broker.hostname not in ("127.0.0.1", "localhost", "::1")
        ):
            raise ValueError("Use a private socket or loopback Redis")
        return self


class Settings(ClusterSettings):
    retry: RetryPolicy = RetryPolicy()
    models: tuple[Model, ...] = Field(default=(), max_length=12)
    groq_key: SecretStr | None = None
    ollama_port: int = Field(default=11434, ge=1, le=65535)
    inference_policy: Policy = "latency"
    inference_memory_mib: int = Field(default=2048, ge=1, le=65536)
    inference_cache_seconds: int = Field(default=0, ge=0, le=900)
    inference_timeout: float = Field(default=15, gt=0, le=30)
    database_url: SecretStr
    session_secret: SecretStr = Field(min_length=32)
    allow_registration: bool = False
    session_seconds: int = Field(default=3600, ge=60, le=86400)
    log_level: Literal["INFO", "WARNING", "ERROR", "DEBUG"] = "INFO"
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:8000",)
    bind_host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    local_slots: int = Field(default=4, ge=1, le=4)
    readiness_seconds: float = Field(default=2, gt=0, le=5)

    @model_validator(mode="after")
    def check_settings(self) -> Self:
        if self.execution_backend == "serverless":
            if self.env == "development" or self.models or self.allow_registration:
                raise ValueError(
                    "Hosted mode requires production, closed registration and built-in catalog"
                )
            if not self.groq_key or not self.groq_key.get_secret_value().strip():
                raise ValueError("Hosted mode requires a Groq Free key")
            if self.env == "production" and os.environ.get("IG_CONFIRM_FREE_ONLY") != "yes":
                raise ValueError("Verify all three free plans before enabling hosted execution")
        elif any(m.provider == "groq" for m in self.models):
            raise ValueError("Remote inference requires serverless mode")
        if len({m.name for m in self.models}) != len(self.models):
            raise ValueError("Model tags must be unique")
        try:
            url = make_url(self.database_url.get_secret_value())
        except (ValueError, ArgumentError):
            raise ValueError("Invalid database configuration") from None
        if url.drivername != "postgresql+psycopg" or not url.database:
            raise ValueError("A PostgreSQL database with the psycopg driver is required")
        if self.env == "test" and url.database != "inferencegrid_test":
            raise ValueError("Tests require the isolated inferencegrid_test database")
        if self.env != "test" and url.database == "inferencegrid_test":
            raise ValueError("Test database requires test mode")
        if self.env == "production":
            signing = self.session_secret.get_secret_value()
            production_secret(signing)
            if self.worker_secret and signing == self.worker_secret.get_secret_value():
                raise ValueError("Use independent session and worker keys")
            if any(os.environ.get(k) for k in ("PGHOST", "PGHOSTADDR", "PGSERVICE")):
                raise ValueError("Configure production database host only through IG_DATABASE_URL")
            if url.database == "inferencegrid_dev" or self.log_level == "DEBUG":
                raise ValueError("Development configuration forbidden in production")
            if (
                url.host
                and not url.host.startswith("/")
                and url.query.get("sslmode") != "verify-full"
            ):
                raise ValueError("Production PostgreSQL TCP requires verify-full")
            if any(k in url.query for k in ("host", "hostaddr", "service", "dbname")):
                raise ValueError("Use a single explicit database target")
        if not self.allowed_origins or not self.session_secret.get_secret_value().strip():
            raise ValueError("Origins and signing key are required")
        for value in self.allowed_origins:
            origin = urlsplit(value)
            if (
                not origin.hostname
                or origin.username is not None
                or value != f"{origin.scheme}://{origin.netloc}"
                or origin.scheme not in {"http", "https"}
                or "*" in value
            ):
                raise ValueError("Provide explicit HTTP(S) origins without paths")
            if self.env == "production" and origin.hostname in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Development origins forbidden in production")
            if origin.scheme == "http" and (
                self.env == "production" or origin.hostname not in {"127.0.0.1", "localhost", "::1"}
            ):
                raise ValueError("Only local development may use HTTP")
        if self.bind_host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Bind to loopback behind a trusted proxy")
        return self

    @property
    def secure_cookie(self) -> bool:
        return self.env == "production" or all(o.startswith("https:") for o in self.allowed_origins)


def load_settings() -> Settings:
    mode = os.environ.get("IG_ENV", "development")
    # Production must never inherit local secrets from a developer's .env.
    source = {"development": ".env", "test": ".env.test"}.get(mode)
    settings = Settings(_env_file=source)
    if settings.env != mode:
        raise ValueError("Set IG_ENV explicitly to select a non-development environment")
    return settings
