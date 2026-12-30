# API entry point

Run `uv run --locked python -m apps.api.main` after completing the [local setup](../../README.md). The factory binds the lifespan-managed engine and request services. The session, workflow, health, registry and collaboration routers implement the [HTTP contracts](../../docs/API.md). Only the host may submit a message or modify context.
