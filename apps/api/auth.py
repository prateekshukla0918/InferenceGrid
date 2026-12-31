import secrets
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.security import APIKeyCookie
from inferencegrid.authentication import Claims, resolve_user
from inferencegrid.errors import ServiceError
from inferencegrid.persistence.models import User
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator

from .dependencies import Database, Services

router = APIRouter(prefix="/auth", tags=["sessions"])
COOKIE = "ig_session"
SessionCookie = Annotated[str | None, Depends(APIKeyCookie(name=COOKIE, auto_error=False))]
Csrf = Annotated[
    str | None, Header(alias="X-CSRF-Token", description="Required for cookie-authenticated writes")
]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr = Field(max_length=254)
    password: SecretStr = Field(min_length=12, max_length=128)

    @field_validator("password")
    @classmethod
    def check_bytes(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode()) > 256:
            raise ValueError("Password too long")
        return value


class Profile(BaseModel):
    id: UUID
    email: str
    role: str


class SessionView(BaseModel):
    user: Profile
    csrf_token: str
    expires_at: datetime


def profile(user: User) -> Profile:
    return Profile(id=user.id, email=user.email_normalized, role=user.role)


def session_view(user: User, claims: Claims) -> SessionView:
    return SessionView(
        user=profile(user), csrf_token=claims.csrf_token, expires_at=claims.expires_at
    )


def check_origin(request: Request, services: Services) -> None:
    origins = request.headers.getlist("origin")
    if len(origins) != 1 or origins[0] not in services.settings.allowed_origins:
        raise ServiceError(403, "ORIGIN_DENIED", "Trusted Origin required.")


def check_csrf(request: Request, services: Services, claims: Claims, token: str | None) -> None:
    check_origin(request, services)
    if not token or not token.isascii() or not secrets.compare_digest(token, claims.csrf_token):
        raise ServiceError(403, "CSRF_FAILED", "Invalid CSRF token.")


async def principal(
    request: Request, db: Database, services: Services, cookie: SessionCookie, csrf: Csrf = None
) -> User:
    claims = services.auth.verify(cookie)
    if request.method not in {"GET", "HEAD"}:
        check_csrf(request, services, claims, csrf)
    services.throttle.check("user", str(claims.user_id), 120)
    return await resolve_user(db, claims)


Owner = Annotated[User, Depends(principal, scope="function")]


def public_identity(request: Request, services: Services, body: Credentials) -> str:
    check_origin(request, services)
    email = body.email.lower()
    services.throttle.check("source", request.client.host if request.client else "unknown", 30)
    services.throttle.check("account", email, 10)
    return email


@router.post("/register", status_code=201)
async def register(
    request: Request, body: Credentials, db: Database, services: Services
) -> Profile:
    if services.settings.env == "production" and not services.settings.allow_registration:
        raise ServiceError(403, "REGISTRATION_CLOSED", "Registration is closed.")
    email = public_identity(request, services, body)
    user = await services.auth.register(db, email, body.password.get_secret_value())
    return profile(user)


@router.post("/login")
async def login(
    request: Request, response: Response, body: Credentials, db: Database, services: Services
) -> SessionView:
    email = public_identity(request, services, body)
    user = await services.auth.login(db, email, body.password.get_secret_value())
    claims, token = services.auth.issue(user)
    response.set_cookie(
        COOKIE,
        token,
        max_age=services.settings.session_seconds,
        httponly=True,
        secure=services.settings.secure_cookie,
        samesite="strict",
        path="/api/v1",
    )
    return session_view(user, claims)


@router.get("/me")
async def me(cookie: SessionCookie, db: Database, services: Services) -> SessionView:
    claims = services.auth.verify(cookie)
    services.throttle.check("user", str(claims.user_id), 120)
    return session_view(await resolve_user(db, claims), claims)


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    db: Database,
    services: Services,
    cookie: SessionCookie,
    csrf: Csrf = None,
) -> None:
    if COOKIE in request.cookies:
        claims = services.auth.verify(cookie)
        check_csrf(request, services, claims, csrf)
        user = await resolve_user(db, claims, revoke=True)
        user.session_epoch += 1
    response.delete_cookie(
        COOKIE,
        path="/api/v1",
        httponly=True,
        secure=services.settings.secure_cookie,
        samesite="strict",
    )
