# API entry point

Run `uv run --locked python -m apps.api.main` after completing the [local setup](../../README.md). The factory binds a lifespan-managed supervisor, database engine and request services. Use a single server process. The [HTTP contracts](../../docs/API.md) include owner-scoped start, cancellation, results and event history. Only the host may submit a message or modify context.
