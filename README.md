# InferenceGrid

**Distributed Multi-Agent AI Orchestration & Inference Platform**

InferenceGrid coordinates specialized agents through typed messages, a PostgreSQL registry and a versioned workspace. A local example reads two approved fixture files, checks each claim against the source and produces a report.

**Phase 8 · Security and performance hardening.** Review the [deployment gates](docs/SECURITY.md) and [local benchmark](docs/BENCHMARKS.md). Build a graph in Workflow Studio, watch a distributed run, inspect retries and compare claims with their evidence. The dashboard uses the existing scheduler, Redis workers and [local Ollama or deterministic agents](docs/INFERENCE.md). See the [restart demonstration](docs/DEMO_WORKFLOW.md) and [verification record](PROGRESS.md).

## Run locally

Use Python 3.12, uv and native PostgreSQL 17 tools. On Apple Silicon with Homebrew, install any missing prerequisites with `brew install python@3.12 uv postgresql@17`. Local execution requires only PostgreSQL. Distributed execution and the full integration suite also need Redis 7+. Run from a short checkout path for the private Unix sockets. No Docker Desktop or paid service is required.

```sh
export PATH="$(brew --prefix postgresql@17)/bin:$PATH"
uv sync --locked
# First setup only. Starts the private server and creates both databases.
sh scripts/postgres.sh init
uv run --locked alembic upgrade head
IG_ENV=test uv run --locked alembic upgrade head
export IG_ALLOWED_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:8000"]'
uv run --locked python -m apps.api.main
```

On later starts use `sh scripts/postgres.sh status || sh scripts/postgres.sh start` in place of `init`. The script uses the ignored `.local/pg17` directory, peer authentication, no TCP listener and separate unprivileged roles. It refuses existing cluster paths on initialization. It creates private `.env` and `.env.test` files with independent random signing keys and socket URLs, preserving existing files. Stop the API with Ctrl+C, then stop only this cluster with `sh scripts/postgres.sh stop`. Both databases persist.

Open [Swagger UI](http://127.0.0.1:8000/docs) or [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). In another terminal run the repeatable example against this local development server.

```sh
uv run --locked python scripts/smoke.py
```

The script registers and signs in two generated users, verifies `/auth/me`, creates and reads a draft, checks foreign access, revises and deletes its own draft, then logs out and checks revocation. It leaves two synthetic accounts per run. Credentials stay in memory. Wait for the one-minute rate window if repeated runs return 429.

### Open the dashboard

Use Node.js 26.14.0 and pnpm 12.26.0. Start the API with the allowed origins above. In another terminal run the following from the repository root.

```sh
cd apps/web
pnpm install --frozen-lockfile
pnpm dev
```

Open [InferenceGrid](http://127.0.0.1:5173). Register or sign in, choose **Workflows → Repository template**, then **Validate**, **Save draft** and **Run workflow**. Loading the template registers missing agent roles for your account. Select a node to inspect the accepted output and attempts. Open **View report** to compare source lines with unresolved findings.

The default deterministic review works without a model download. For real inference, first [configure the pinned local model](docs/INFERENCE.md) on the API and choose **Run settings → Ollama**. For worker activity, use the distributed setup below. New users are owners. Only an existing operator can view pool statistics, model health and aggregate usage. Owners can inspect their own routing decisions. See the [client guide](apps/web/README.md) for the proxy, live updates and browser verification.

### Run the DAG review

Use one API process. The local supervisor owns up to four active workflows. Set `IG_LOCAL_SLOTS` from 1 to 4 to limit simultaneous invocations across this process, default 4. Individual drafts use `limits.concurrency` from 1 to 4, default 2. A start returns immediately after queuing. Fetch status with `GET /api/v1/workflows/{workflow_id}`.

```sh
# Once the isolated test database is migrated, these run without an API server.
IG_ENV=test uv run --locked python -m inferencegrid.orchestration.demo
IG_ENV=test uv run --locked python scripts/dag_benchmark.py

# In a separate terminal with the loopback API running
uv run --locked python scripts/dag_smoke.py
```

The [demonstration](docs/DEMO_WORKFLOW.md) includes success, controlled failure, cancellation and expansion. These commands create synthetic accounts and durable test records. The live smoke script writes to the database of the running server. Read the [benchmark methodology](docs/BENCHMARKS.md) and [retry and recovery procedure](docs/WORKFLOW_LIFECYCLE.md) before interpreting results.

### Run independent workers

After the database setup above, stop the local API before switching profiles. Run these commands at the repository root. The optional native build needs a C toolchain, make, curl and shasum. It verifies the Redis source archive digest and builds the server and CLI under ignored `.local`. Skip the build if Redis 7+ and its CLI are already on PATH.

```sh
sh scripts/redis.sh install
sh scripts/redis.sh start
sh scripts/redis.sh status
IG_ENV=test sh scripts/redis.sh start
export IG_ALLOWED_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:8000"]'
IG_EXECUTION_BACKEND=distributed uv run --locked python -m apps.api.main
```

Start each worker in its own terminal. The helper creates a separate private bootstrap credential for each environment. Each process registers a fresh instance.

```sh
IG_EXECUTION_BACKEND=distributed uv run --locked python -m apps.worker.main --name alpha
IG_EXECUTION_BACKEND=distributed uv run --locked python -m apps.worker.main --name beta
```

Run `uv run --locked python scripts/dag_smoke.py` from another terminal. Alternatively use the standalone [failure demonstrations](docs/DEMO_WORKFLOW.md) on the test services with `IG_ENV=test uv run --locked python -m apps.demos.demo`. The harness starts its own loopback server and worker processes. Stop the interactive workers with Ctrl+C before stopping the API. Use `sh scripts/redis.sh stop` and `IG_ENV=test sh scripts/redis.sh stop` for the private services. See [capacity, timing, credentials and recovery](docs/DISTRIBUTED_EXECUTION.md).

### Replay the original Phase 2 collaboration example

With the local cluster initialized, run these commands from the repository root. The API server can be stopped.

```sh
sh scripts/postgres.sh status || sh scripts/postgres.sh start
IG_ENV=test uv run --locked alembic upgrade head
IG_ENV=test uv run --locked python -m inferencegrid.agents.demo
```

The command creates a synthetic owner, four built-in definitions and one draft in the test database. It prints the committed report, the role revisions and the ordered message types. Check that the component and PostgreSQL declarations have line references and the claim about two regions stays unresolved. See the [walkthrough](docs/DEMO_WORKFLOW.md) for the actual output and retention details.

### Configuration

The application reads `IG_ENV` from the process to choose development (`.env`), test (`.env.test`) or production (process only). Process values override files. For manual setup use `.env.example` as a field list. Supply `IG_DATABASE_URL` with driver `postgresql+psycopg` and an independent `IG_SESSION_SECRET` of at least 32 characters per environment. Generate each privately using `python3.12 -c 'import secrets; print(secrets.token_urlsafe(48))'`. Use `inferencegrid_test` exclusively for tests. Do not export a development URL when testing.

Default bind address is `127.0.0.1:8000`. Keep the API on loopback. Match `IG_ALLOWED_ORIGINS` (JSON array) to the browser origin. Production requires HTTPS origins, external secrets and TLS termination. The local profile has not been approved for public deployment.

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

Integration tests require the migrated test database, the isolated test Redis instance and a worker credential. They exercise upgrade, downgrade to base and re-upgrade in a fresh rollback-only schema. Never run a base downgrade on populated data. For a new, empty disposable test database only, the explicit round trip is `IG_ENV=test uv run --locked alembic downgrade base` followed by `IG_ENV=test uv run --locked alembic upgrade head`.

## How a distributed run works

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
| Scheduling and agents | Kahn validation, a ready heap, durable joins, bounded AsyncIO execution and typed agent messages |
| Storage and dispatch | PostgreSQL 17, SQLAlchemy, Alembic, transactional outbox and Redis Streams |
| Inference | Async Ollama and fixture adapters, capability routing, token reservations and scoped caching |
| Dashboard | React, TypeScript, React Flow, Tailwind CSS, Vite, pnpm and WebSockets with REST replay |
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

`apps/api` contains the control plane, `apps/worker` runs the execution client and `apps/demos` holds the process harness. [apps/web](apps/web/README.md) contains the dashboard. The [shared package](packages/inferencegrid/README.md) separates domain policy from HTTP. GitHub Actions runs frontend checks and builds alongside Python unit, PostgreSQL, Redis and process tests on main pushes and pull requests.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development standards and checks.
