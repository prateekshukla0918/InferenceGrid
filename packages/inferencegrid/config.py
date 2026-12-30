"""Validated control-plane configuration. Never log the source environment."""

import os
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IG_", extra="ignore", hide_input_in_errors=True, frozen=True
    )
    env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    session_secret: SecretStr = Field(min_length=32)
    session_seconds: int = Field(default=3600, ge=60, le=86400)
    log_level: Literal["INFO", "WARNING", "ERROR", "DEBUG"] = "INFO"
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:8000",)
    bind_host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    local_slots: int = Field(default=4, ge=1, le=4)
    readiness_seconds: float = Field(default=2, gt=0, le=5)

    @model_validator(mode="after")
    def check_settings(self) -> Self:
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
            if origin.scheme == "http" and (
                self.env == "production" or origin.hostname not in {"127.0.0.1", "localhost", "::1"}
            ):
                raise ValueError("Only local development may use HTTP")
        if self.env != "production" and self.bind_host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Bind to loopback in local environments")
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
