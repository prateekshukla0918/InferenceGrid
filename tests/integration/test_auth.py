from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import AsyncClient
from inferencegrid.persistence.models import User
from sqlalchemy import select

from apps.api.auth import COOKIE
from apps.api.dependencies import Resources

from .support import client_for, credentials, sign_in


async def test_registration_login_and_password_storage(app: FastAPI, client: AsyncClient) -> None:
    data = credentials()
    data["email"] = data["email"].upper()
    response = await client.post("auth/register", json=data)
    assert response.status_code == 201
    assert set(response.json()) == {"id", "email", "role"}
    email = data["email"].lower()
    assert response.json()["email"] == email
    assert (await client.post("auth/register", json={**data, "email": email})).status_code == 409
    services: Resources = app.state.resources
    async with services.sessions() as session:
        user = await session.scalar(select(User).where(User.email_normalized == email))
        assert user and user.password_hash.startswith("$argon2id$")
        assert services.auth.hasher.verify(user.password_hash, data["password"])
    login = await client.post("auth/login", json=data)
    assert login.status_code == 200
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=" in cookie
    me = await client.get("auth/me")
    assert me.json() == login.json()
    assert me.json()["user"] == response.json()
    for result in (response, login, me):
        assert data["password"] not in result.text and "password_hash" not in result.text
        assert result.headers["cache-control"] == "no-store"


async def test_rejected_credentials_and_origins(client: AsyncClient) -> None:
    body = credentials()
    denied = await client.post(
        "auth/register", json=body, headers={"origin": "https://untrusted.example"}
    )
    assert denied.status_code == 403
    assert (
        await client.post("auth/register", json={**body, "password": "short"})
    ).status_code == 422
    assert (await client.post("auth/register", json=body)).status_code == 201
    assert (
        await client.post("auth/login", json={**body, "password": credentials()["password"]})
    ).status_code == 401
    assert (await client.post("auth/login", json=credentials())).status_code == 401
    assert (await client.get("auth/me")).status_code == 401
    assert (await client.get("workflows")).status_code == 401
    client.cookies.set(COOKIE, "invalid")
    assert (await client.get("auth/me")).status_code == 401


async def test_expired_signed_session(app: FastAPI, client: AsyncClient) -> None:
    await sign_in(client)
    services: Resources = app.state.resources
    claims = services.auth.verify(client.cookies[COOKIE])
    claims.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    client.cookies.clear()
    client.cookies.set(COOKIE, services.auth.signer.dumps(claims.model_dump(mode="json")))
    assert (await client.get("auth/me")).status_code == 401


async def test_csrf_and_logout_revokes_all_sessions(app: FastAPI, client: AsyncClient) -> None:
    assert (await client.post("auth/logout")).status_code == 204
    body = await sign_in(client)
    old = client.cookies[COOKIE]
    async with client_for(app) as second:
        assert (await second.post("auth/login", json=body)).status_code == 200
        assert (await second.post("auth/logout")).status_code == 403
        assert (
            await client.post("auth/logout", headers={"X-CSRF-Token": "wrong"})
        ).status_code == 403
        assert (await client.post("auth/logout")).status_code == 204
        assert COOKIE not in client.cookies
        client.cookies.set(COOKIE, old)
        assert (await client.get("auth/me")).status_code == 401
        assert (await second.get("auth/me")).status_code == 401
