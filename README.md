# InferenceGrid

**Distributed Multi-Agent AI Orchestration & Inference Platform**

InferenceGrid is a proposed execution platform for coordinating specialized AI agents across dependency-aware workflows. Its first demonstration will analyze a pinned repository, run independent reviews and verify each finding against source evidence before writing a report.

**Phase 1 · Backend foundation.** FastAPI supports accounts, cookie sessions, owner-scoped workflow drafts, persistent history, structured request logs and database readiness. Drafts stay in `CREATED`. Agent registration, graph execution, workers, model calls, dashboards and benchmarks remain planned. See [progress and verification](PROGRESS.md) and the [phase roadmap](ROADMAP.md).

## Run locally

Use Python 3.12, uv and native PostgreSQL 17 tools. On Apple Silicon with Homebrew, install any missing prerequisites with `brew install python@3.12 uv postgresql@17`. Redis, containers, Node.js, model downloads and paid services are unnecessary. Run from the repository root. Use a short checkout path for the PostgreSQL Unix socket.

```sh
export PATH="$(brew --prefix postgresql@17)/bin:$PATH"
uv sync --locked
# First setup only. Starts the private server and creates both databases.
sh scripts/postgres.sh init
uv run --locked alembic upgrade head
IG_ENV=test uv run --locked alembic upgrade head
uv run --locked python -m apps.api.main
```

On later starts use `sh scripts/postgres.sh status || sh scripts/postgres.sh start` in place of `init`. The script uses the ignored `.local/pg17` directory, peer authentication, no TCP listener and separate unprivileged roles. It refuses existing cluster paths on initialization. It creates private `.env` and `.env.test` files with independent random signing keys and socket URLs, preserving existing files. Stop the API with Ctrl+C, then stop only this cluster with `sh scripts/postgres.sh stop`. Both databases persist.

Open [Swagger UI](http://127.0.0.1:8000/docs) or [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). In another terminal run the repeatable example against this local development server.

```sh
uv run --locked python scripts/smoke.py
```

The script registers and signs in two generated users, verifies `/auth/me`, creates and reads a draft, checks foreign access, revises and deletes its own draft, then logs out and checks revocation. It leaves two synthetic accounts per run. Credentials stay in memory. Wait for the one-minute rate window if repeated runs return 429.

### Configuration

The application reads `IG_ENV` from the process to choose development (`.env`), test (`.env.test`) or production (process only). Process values override files. For manual setup use `.env.example` as a field list. Supply `IG_DATABASE_URL` with driver `postgresql+psycopg` and an independent `IG_SESSION_SECRET` of at least 32 characters per environment. Generate each privately using `python3.12 -c 'import secrets; print(secrets.token_urlsafe(48))'`. Use `inferencegrid_test` exclusively for tests. Do not export a development URL when testing.

Default bind address is `127.0.0.1:8000`. Match `IG_ALLOWED_ORIGINS` (JSON array) to the server origin if changing `IG_BIND_HOST` or `IG_PORT`. Production requires HTTPS origins, external secrets and TLS termination. The local profile has not been approved for public deployment.

### Verify the backend

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked python scripts/check_docs.py
uv run --locked pytest -q tests/unit
IG_ENV=test uv run --locked alembic check
IG_ENV=test uv run --locked pytest -q tests/integration
uv audit --locked
```

Integration tests require the migrated test database. They exercise upgrade, downgrade to base and re-upgrade in a fresh rollback-only schema. Never run a base downgrade on populated data. For a new, empty disposable test database only, the explicit round trip is `IG_ENV=test uv run --locked alembic downgrade base` followed by `IG_ENV=test uv run --locked alembic upgrade head`.

## How a run will work

1. An authenticated owner submits a bounded graph. The agent registry selects authorized specialists by capability.
2. A custom Python scheduler validates dependencies, orders ready tasks and commits each dispatch intent with workflow state in PostgreSQL.
3. Independent workers pull from Redis Streams and acquire leased attempts. A generation check protects the accepted result when a delivery repeats.
4. The inference engine selects a compatible healthy model within the remaining budget. A deterministic test path stays visibly separate from genuine local inference.
5. A verifier checks source references. Owners follow committed events over REST or WebSockets and receive a report with evidence and limitations.

The [architecture diagrams](docs/ARCHITECTURE.md) show the proposed control, data and recovery paths.

## Technology stack and planned extensions

| Area | Baseline |
| --- | --- |
| Control plane | Python 3.12, FastAPI, Pydantic, Uvicorn and AsyncIO |
| Scheduling and agents | Independently implemented DAG scheduler, typed agent messages and bounded templates |
| Storage and dispatch | PostgreSQL 17, SQLAlchemy, Alembic and Redis 7+ Streams |
| Inference | Explicit fixture adapter for tests, Ollama for genuine local inference, optional future remote adapters |
| Dashboard | React, TypeScript, Vite, pnpm and WebSockets with REST replay |
| Development | uv, Ruff, mypy, pytest, native services or optional Docker Compose |
| Operations | Structured logs, correlation IDs, metrics and trace context with optional OpenTelemetry export |

## Explore the repository

Start with the [requirements](docs/REQUIREMENTS.md) and [Autonomous Repository Intelligence demo](docs/DEMO_WORKFLOW.md). The baseline targets an Apple M3 with 8 GB of memory. Reviewing the design requires no services, GPU, paid API or model download.

| Topic | Documents |
| --- | --- |
| Design rationale | [Architecture](docs/ARCHITECTURE.md) · [Decision records](docs/DECISIONS.md) · [Interview guide](docs/INTERVIEW_GUIDE.md) |
| Execution | [Workflow lifecycle](docs/WORKFLOW_LIFECYCLE.md) · [Agent protocol](docs/AGENT_PROTOCOL.md) · [Inference strategy](docs/INFERENCE.md) |
| Interfaces and safeguards | [PostgreSQL schema](docs/DATABASE.md) · [API contracts](docs/API.md) · [Security and threat model](docs/SECURITY.md) |
| Delivery | [Benchmarks](docs/BENCHMARKS.md) · [Roadmap](ROADMAP.md) · [Progress](PROGRESS.md) · [Contributing](CONTRIBUTING.md) |

`apps/api` contains the control plane. `apps/web` is reserved for the dashboard. The [shared package](packages/inferencegrid/README.md) separates domain policy from HTTP. `tests/` includes unit and PostgreSQL integration checks. The GitHub workflow runs them on pushes to main and pull requests.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development standards and checks.
