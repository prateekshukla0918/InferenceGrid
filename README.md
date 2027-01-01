# InferenceGrid

InferenceGrid runs multi-agent workflows across independent workers and shows how each result was produced. Its Python scheduler coordinates tasks, its inference engine selects a local model, and its React dashboard follows a run from the first dispatch to the final evidence check.

The bundled repository review illustrates a useful distinction. A model can suggest a performance test. Only a matching source declaration can establish that the fixture uses PostgreSQL 17. The report keeps the suggestion unresolved.

**[Open the live dashboard](https://inferencegrid.vercel.app)** · Invite-only sign-in. The hosted application runs the same DAG and evidence pipeline on Vercel Hobby with Neon Free PostgreSQL and Groq Free. A verified six-task review made three uncached GPT-OSS 20B calls and retained the report across sign-ins.

Keep the monitor open during hosted execution. The service permits one run at a time, ten starts per rolling day, six fixed tasks, three analyses, 60 seconds and 7,200 tokens per run. It polls durable events. For independent Redis workers, recovery and local Ollama inference, follow the local instructions below. See the [hosted guide](infra/VERCEL.md) for data sharing and quota behavior.

The [single-host guide](infra/README.md) covers HTTPS, private services and revocable reviewer accounts. [Verification record](PROGRESS.md) · [GitHub Actions](https://github.com/prateekshukla0918/InferenceGrid/actions)

![The live execution monitor shows a completed planner, a running analyst and two ready branches alongside the worker inspector and event timeline.](docs/screenshots/live.png)

<details>
<summary>Workflow Studio and the evidence report from the same local Ollama run</summary>

![Editing a six-task workflow and the architecture analyst settings.](docs/screenshots/studio.png)

![Two verified file declarations and two unresolved findings in the final report.](docs/screenshots/report.png)

</details>

## Architecture

The diagram shows the distributed deployment. The hosted version runs the scheduler inside a Vercel Function.

```mermaid
flowchart LR
    UI[React dashboard] <-->|HTTPS and WSS| Edge[nginx]
    Edge <-->|Loopback| API[FastAPI control plane]
    API <-->|Transactions and replay| DB[(PostgreSQL)]
    API -->|Outbox relay| Queue[(Redis Streams)]
    Queue -->|Deliveries| Workers[Independent workers]
    Workers <-->|Claims, leases and results| API
    API <-->|Structured inference| Model[Local Ollama]
```

The diagram shows the release configuration. Development uses a Vite proxy. The control plane contains the independently implemented collaboration engine, scheduler, outbox relay and inference router.

| Engineering problem | Implementation |
| --- | --- |
| Coordinate specialized agents | Four roles exchange typed messages against a versioned workspace. Tool grants and task identities come from the host. |
| Schedule a graph | Kahn's algorithm rejects cycles. A priority heap orders runnable tasks. Fan-in waits for committed parents. |
| Survive interrupted dispatch | A transactional outbox stores dispatch intent with the state transition. A relay publishes to Redis Streams. |
| Reject obsolete results | Workers acquire time-limited leases. A new generation fences out a late worker before it can update context or release children. |
| Control inference costs | Filter by capability, health and memory, then rank by policy. Reserve tokens before generation and reconcile usage. Cache eligible results by owner and configuration. |
| Resume after a restart | PostgreSQL holds the checkpoint, including accepted outputs, deadlines and retries. The controller reconstructs pending work. The browser resumes from a durable event cursor. |

[Architecture details](docs/ARCHITECTURE.md) · [Worker failure walkthrough](docs/DEMO_WORKFLOW.md) · [Interview guide](docs/INTERVIEW_GUIDE.md)

## What was measured

On an Apple M3 with 8 GiB RAM, two Redis workers ran the six-task fixture with local Qwen2.5 0.5B Q4_K_M. After warmup, three owners each ran an uncached review followed by a cached repeat.

| Median queue to completion | Effective task rate | New tokens per run |
| --- | ---: | ---: |
| Uncached · 782.283 ms | 7.67 tasks/s | 149 |
| All three requests cached · 483.025 ms | 12.42 tasks/s | 0 |

The cached median was **38.3% lower**. The measurement excludes startup, draft creation and browser rendering. The sample is too small to estimate tail latency or public capacity. See the [protocol and samples](docs/BENCHMARKS.md).

## Run locally

Use Python 3.12, uv and native PostgreSQL 17 tools. On Apple Silicon with Homebrew, install any missing prerequisites with `brew install python@3.12 uv postgresql@17`. Local execution requires only PostgreSQL. Distributed execution and the full integration suite also need Redis 7+. Run from a short checkout path for the private Unix sockets. No Docker Desktop or paid service is required.

```sh
git clone https://github.com/prateekshukla0918/InferenceGrid.git
cd InferenceGrid
# Homebrew on macOS. Elsewhere put PostgreSQL 17 tools on PATH.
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

### Reproduce a deterministic DAG review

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

### Run with real local inference

Start the local model server in a dedicated terminal from the repository root.

```sh
export OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$PWD/.local/ollama/models"
export OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1
ollama serve
```

With Redis running, stop the previous API and workers. In the API terminal set the model profile before restarting. The model tag must match the [approved digest](docs/INFERENCE.md).

```sh
# First setup only
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen2.5:0.5b
export IG_ALLOWED_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:8000"]'
export IG_MODELS=$(sed -n "s/^IG_MODELS='\\(.*\\)'$/\\1/p" infra/api.env.example)
export IG_OLLAMA_PORT=11435 IG_INFERENCE_CACHE_SECONDS=300
IG_EXECUTION_BACKEND=distributed uv run --locked python -m apps.api.main
```

Restart the workers with the two commands above. Choose **Repository template → Run settings → Ollama**, validate and run. Inspect **Inference** for the selected revision, charged tokens and cache status. Repeating the same review under the same owner within five minutes can reuse results. To reproduce the benchmark separately, follow the [test profile](docs/INFERENCE.md).

### Replay the original collaboration example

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

## Limits and delivery guarantees

- The review reads two controlled files. There is no arbitrary repository checkout, shell execution or general-purpose tool access.
- Dispatch is at least once. Fencing protects committed results. Computation can repeat, and external effects would need their own idempotency.
- The tested setup has one controller on a trusted host. Real inference requires the pinned Ollama artifact. Worker and aggregate model views require an operator.
- A local TLS rehearsal exercised the production browser build, restart and restore. Public DNS, trusted certificates, host capacity and unattended operation remain unverified.

## Technology stack

| Area | Baseline |
| --- | --- |
| Control plane | Python 3.12, FastAPI, Pydantic, Uvicorn and AsyncIO |
| Scheduling and agents | Kahn validation, a ready heap, durable joins, bounded AsyncIO execution and typed agent messages |
| Storage and dispatch | PostgreSQL 17, SQLAlchemy, Alembic, transactional outbox and Redis Streams |
| Inference | Async Ollama and fixture adapters, capability routing, token reservations and scoped caching |
| Dashboard | React, TypeScript, React Flow, Tailwind CSS, Vite, pnpm and WebSockets with REST replay |
| Development | uv, Ruff, mypy, pytest, ESLint, Prettier and Playwright Core |
| Operations | Structured logs, correlation IDs, nginx, systemd service templates and PostgreSQL backups |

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
