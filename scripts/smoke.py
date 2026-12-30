"""Exercise a running local API with two fresh, synthetic identities."""

import secrets
from uuid import uuid4

import httpx

BASE = "http://127.0.0.1:8000"


def account(client: httpx.Client) -> None:
    credentials = {
        "email": f"smoke-{uuid4().hex}@example.org",
        "password": secrets.token_urlsafe(32),
    }
    client.post("auth/register", json=credentials).raise_for_status()
    session = client.post("auth/login", json=credentials).raise_for_status()
    client.headers["X-CSRF-Token"] = session.json()["csrf_token"]
    client.get("auth/me").raise_for_status()


def main() -> None:
    with (
        httpx.Client(
            base_url=BASE + "/api/v1/", headers={"Origin": BASE}, trust_env=False
        ) as owner,
        httpx.Client(
            base_url=BASE + "/api/v1/", headers={"Origin": BASE}, trust_env=False
        ) as other,
    ):
        owner.get("health/live").raise_for_status()
        owner.get("health/ready").raise_for_status()
        account(owner)
        account(other)
        draft = {
            "name": "Inventory fixture",
            "provider_mode": "test",
            "graph": {
                "nodes": [
                    {
                        "key": "inventory",
                        "agent_id": str(uuid4()),
                        "capability": "repository.inventory",
                        "priority": 50,
                        "input": {"snapshot_id": "fixture-v1"},
                    }
                ],
                "edges": [],
            },
        }
        created = owner.post(
            "workflows", json=draft, headers={"Idempotency-Key": uuid4().hex}
        ).raise_for_status()
        path = "workflows/" + created.json()["id"]
        saved = owner.get(path).raise_for_status()
        assert saved.json() == created.json() and saved.json()["state"] == "CREATED"
        match = {"If-Match": saved.headers["etag"]}
        assert other.get(path).status_code == 404
        assert other.patch(path, headers=match, json={"name": "denied"}).status_code == 404
        assert other.delete(path, headers=match).status_code == 404
        updated = owner.patch(
            path, headers=match, json={"name": "Updated draft"}
        ).raise_for_status()
        assert updated.json()["revision"] == 2
        assert (
            owner.get("workflows").raise_for_status().json()["items"][0]["name"] == "Updated draft"
        )
        owner.delete(path, headers={"If-Match": updated.headers["etag"]}).raise_for_status()
        assert owner.get(path).status_code == 404
        previous = owner.cookies["ig_session"]
        owner.post("auth/logout").raise_for_status()
        other.post("auth/logout").raise_for_status()
        owner.cookies.set("ig_session", previous)
        assert owner.get("auth/me").status_code == 401
    print("PASS: health, registration, login, draft CRUD, ownership and revoked cookie replay")


if __name__ == "__main__":
    main()
