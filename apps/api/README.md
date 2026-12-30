# API entry point

Run `uv run python -m apps.api.main` after completing the [local setup](../../README.md). The factory binds the lifespan-managed engine and request services. HTTP contracts live in the session, workflow and health routers. Keep scheduling and domain policy independent of ASGI.
