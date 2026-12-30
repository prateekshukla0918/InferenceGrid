import secrets
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

ORIGIN = "http://127.0.0.1:8000"


def client_for(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN + "/api/v1/", headers={"Origin": ORIGIN}
    )


def credentials() -> dict[str, str]:
    return {"email": f"{uuid4().hex}@example.org", "password": secrets.token_urlsafe(24)}


async def sign_in(client: AsyncClient) -> dict[str, str]:
    body = credentials()
    assert (await client.post("auth/register", json=body)).status_code == 201
    login = await client.post("auth/login", json=body)
    assert login.status_code == 200
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    return body
