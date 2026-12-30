"""Drive a running loopback API through a complete six-task fixture review."""

import time
from uuid import UUID, uuid4

import httpx
from inferencegrid.agents.catalog import PRIMARY, Role, allowed_tools
from inferencegrid.orchestration.demo import review
from smoke import BASE, account


def main() -> None:
    with (
        httpx.Client(
            base_url=BASE + "/api/v1/", headers={"Origin": BASE}, trust_env=False
        ) as owner,
        httpx.Client(
            base_url=BASE + "/api/v1/", headers={"Origin": BASE}, trust_env=False
        ) as other,
    ):
        account(owner)
        account(other)
        ids = {}
        for role in Role:
            registered = owner.post(
                "agents",
                json={
                    "name": role.value,
                    "role": role.value,
                    "capabilities": [{"capability": PRIMARY[role].value}],
                    "tool_grants": list(allowed_tools(role)),
                },
            ).raise_for_status()
            ids[role] = UUID(registered.json()["id"])
        draft = review(ids).model_dump(mode="json")
        validated = owner.post("workflows/validate", json=draft).raise_for_status()
        assert validated.json()["valid"]
        created = owner.post(
            "workflows", json=draft, headers={"Idempotency-Key": uuid4().hex}
        ).raise_for_status()
        path = "workflows/" + created.json()["id"]
        headers = {"Idempotency-Key": uuid4().hex, "If-Match": created.headers["etag"]}
        assert other.post(path + "/start", headers=headers).status_code == 404
        queued = owner.post(path + "/start", headers=headers).raise_for_status()
        assert queued.status_code == 202 and queued.json()["state"] == "QUEUED"
        assert owner.post(path + "/start", headers=headers).status_code == 200
        assert other.post(path + "/cancel").status_code == 404
        for _ in range(60):
            state = owner.get(path).raise_for_status().json()["state"]
            if state in {"COMPLETED", "CANCELLED", "FAILED"}:
                break
            time.sleep(0.15)
        assert state == "COMPLETED", state
        result = owner.get(path + "/results").raise_for_status().json()
        assert result["complete"] and len(result["report"]["verified"]) == 2
        tasks = owner.get(path + "/tasks").raise_for_status().json()["items"]
        assert len(tasks) == 6
        for task in tasks:
            attempts = (
                owner.get(path + "/tasks/" + task["id"] + "/attempts")
                .raise_for_status()
                .json()["items"]
            )
            assert len(attempts) == 1 and attempts[0]["state"] == "SUCCEEDED"
        for suffix in (
            "/tasks",
            "/tasks/" + tasks[0]["id"],
            "/results",
            "/events",
            "/messages",
            "/context",
        ):
            assert other.get(path + suffix).status_code == 404
        events = owner.get(path + "/events?limit=100").raise_for_status().json()
        assert events["items"][-1]["kind"] == "workflow.completed"
        print(
            created.json()["id"],
            state,
            len(tasks),
            "tasks",
            len(events["items"]),
            "events. Foreign access rejected.",
        )
        owner.post("auth/logout").raise_for_status()
        other.post("auth/logout").raise_for_status()


if __name__ == "__main__":
    main()
