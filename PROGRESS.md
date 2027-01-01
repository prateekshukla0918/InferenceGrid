# InferenceGrid progress

## Serverless deployment · Live verification passed

[Public dashboard](https://inferencegrid.vercel.app) · Invite-only access. The [initial implementation](https://github.com/prateekshukla0918/InferenceGrid/commit/e40d12b) passed [both CI jobs](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/53095115188). The production release includes `8fa3058`, which fixed dashboard routing and supplied a CA bundle for verified TLS. Vercel Hobby uses a dedicated Neon Free project with PostgreSQL 17. The empty database reached Alembic revision `0008` with no schema drift. Production variables are marked sensitive. Deployment was through the Vercel CLI. Git pushes alone do not update production.

- **Public checks** — The dashboard HTML, hosted JavaScript, liveness and readiness returned 200. Anonymous session access returned 401. The API rejected a bad CSRF token with 403 and a 7,201-token validation request with 422. Owner login issued a Secure, HttpOnly, SameSite Strict cookie.
- **Live workflow** — One repository review completed six tasks in 2.404 seconds of server-side execution. Authenticated polling saw event cursors 3, 23 and 49. Three uncached Groq GPT-OSS 20B calls reported 394 input and 135 output tokens. Zero tokens remained reserved. The verifier confirmed ledger-reader and PostgreSQL 17 from fixture lines. The performance guarantee and the model’s proposed measurement remained unresolved.
- **Persistence and limits** — A fresh login returned an identical report. An independent read-only Neon query confirmed the result and exactly one admitted workflow. No provider quota was deliberately exhausted. The rolling cap, single-run limit, fail-fast policy and event polling are documented in the hosted guide. A terminated function can leave unfinished work until the next expiry check. Local workers retain their own recovery path.

The [hosted deployment guide](infra/VERCEL.md) describes the Vercel Function, Neon Free configuration, Groq adapter and limits. The distributed path remains available. Apply migration `0008` before starting either backend. Hosted runs use one request, a PostgreSQL claim, bounded event polling and the existing agent and evidence pipeline.

Local verification passed 170 Python tests and six frontend tests, Alembic upgrade and schema comparison on the isolated test database, Ruff, mypy, frontend lint and formatting, both dashboard builds and documentation checks. Chrome completed the six-task hosted template with four event polls and zero WebSockets on loopback. Groq responses were mocked. Tests covered competing function instances, cancellation during inference, quota rejection and durable reports.

## Phase 9 · Local release before cloud deployment

Started at synchronized `3f6831e`. No account, domain, billable resource or public endpoint was created. The [single-host release guide](infra/README.md) covers production templates, a zero-cost candidate, the proxy, reviewer access, migration and rollback. The [README](README.md) includes the real Phase 7 dashboard screenshots, architecture and startup commands. The [interview guide](docs/INTERVIEW_GUIDE.md) includes a walkthrough and three résumé bullets.

- **Package** — `d713338` passed both [hosted jobs](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/53008894528). CI checked systemd unit definitions with runner executable paths. No system services were installed on the development Mac. The production settings parsed with temporary independent secrets. Private Redis answered PING with port zero and append-only persistence. The owner login command issued and revoked a disposable account.
- **Local release rehearsal** — Built the browser from the frozen lockfile and served it through nginx 1.31.11 on loopback using a temporary certificate and isolated test services. The entry page and readiness returned 200, anonymous session reads returned 401 and registration and the internal worker route returned 404 through the proxy. Chrome checked the Secure, HttpOnly, Strict cookie and followed 55 secure WebSocket events. Two workers completed the six-task review `9e89e926` in 1.73 s. Three uncached Ollama requests charged 149 tokens. Two findings were verified and two remained unresolved. A separate budget rejection produced a dead letter. This single walkthrough is distinct from the [paired benchmark](docs/BENCHMARKS.md).
- **Persistence** — Stopped workers and restarted the API. A fresh login reopened the same completed report. The backup script dumped the test database. A separate PostgreSQL restore preserved schema `0007`, workflow ID, state, token count, event sequence and both finding counts. The temporary restore, dump and credentials were removed. Rehearsal services were stopped.
- **Checks** — 44 backend unit, 123 integration and six frontend tests passed. Both local migration checks reported no drift. Ruff, mypy, ESLint, Prettier, TypeScript, production build, dependency audits, Markdown checks and Mermaid rendering passed.
- **Outstanding** — A zero-cost deployment depends on available free VM capacity, account verification, SSH and DNS. Public TLS, host access controls, Linux service startup and reboot, target resources, off-host backup and a public browser demonstration remain unverified. The local release remains runnable without a hosted preview.

## Phase 8 · Security and performance hardening

Started at synchronized `1f053f1`. The existing four-role fixture review remained the workload. No external ingestion or deployment was added.

1. **Control plane** — `3162c12` tightened production configuration, closed production registration by default, disabled production schema exposure, rejected duplicate origins and bounded uploads, socket inputs, draft attempts and session reads. Idle event reads check ownership and the watermark without fetching the entire workflow or querying an empty history.
2. **Model inputs** — `5f328f0` restricted extraction prompts to recognized declarations and escaped chat delimiters in hypotheses. Tool grants and evidence checks remain independent of model text. Both jobs passed [hosted verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52966968913).
3. **Local verification** — 44 unit and 123 integration tests passed, including the prior 162. Both databases reached `0007` without drift. Ruff, strict mypy, documentation checks, frozen frontend install, lint, formatting, TypeScript, six frontend tests and the production build passed. Locked Python and pnpm audits reported no known vulnerabilities within their coverage.
4. **Browser** — Chrome exercised registration, an owner permission check, draft edits, socket interruption, REST replay and resumption after sequence six, queued cancellation and logout. A temporary test operator ran the Ollama template through two Redis workers. Run `12529e43` finished six tasks in 872 ms with 55 events and 149 tokens. Two declarations were verified, two findings remained unresolved and a separate one-token run produced a dead letter. The temporary operator was disabled and the test processes stopped.
5. **Measurements** — One [paired benchmark](docs/BENCHMARKS.md) measured median queue-to-completion times of 782.283 ms uncached and 483.025 ms cached. These numbers describe a warm, local six-task review.

**Readiness** — The local profile passed. The [Phase 9 checklist](docs/SECURITY.md) covers hosting, trusted service boundaries, credentials, recovery, edge controls, retention and target capacity. Production settings were tested in isolation. Public operation remains unverified. Stop after Phase 8.

## Phase 7 · Interactive dashboard

Started at synchronized `8ccc147` with the repository-local Git identity intact.

1. **Dashboard API** — Added owner-scoped totals, seven days of workflow starts, a count of reclaimed deliveries for operators, and a bounded WebSocket feed over the existing event history. Loopback integration tests exercise real connections, cursor replay, origin rejection, ownership, logout revocation and anonymous denial. All 42 unit and 120 integration tests, schema checks, static checks and the locked dependency audit passed. Next, connect the dashboard, workflow studio and execution monitor.
2. **Interactive dashboard** — `74bb3dc` passed [hosted API verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52960938993). Added the React client, protected navigation, editable and live graphs, timeline, cancellation, model and worker views, retry history, dead letters and evidence reports. The locked install, lint, formatting, strict TypeScript, six focused tests, production build and production dependency audit passed locally. Chrome exercised the distributed Ollama workflow, a budget failure, session and role checks, reconnection and cancellation. Next, verify the combined CI run and publish startup and reproduction instructions.
3. **Publication** — `1ae9388` passed both [hosted jobs](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52963685583). GitHub Actions checks the client lockfile, code, tests and production build independently of the backend job. The Chrome and Ollama walkthroughs run locally.

### Launch and verification

Follow the [setup guide](README.md) for the database and API. Allow the Vite origin on the API with `IG_ALLOWED_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:8000"]'`. In a second terminal run `cd apps/web && pnpm install --frozen-lockfile && pnpm dev`. Open [the local dashboard](http://127.0.0.1:5173), sign in and select **Workflows → Repository template**. The [browser test instructions](apps/web/README.md) cover the separate simulated and real-model profiles.

- **Local checks** — 42 unit and 120 integration tests passed, including all 160 prior tests. Ruff, strict mypy, documentation checks, development and test schema checks at `0007`, and the locked Python audit passed. The dashboard passed the six focused tests and checks listed above. No database migration was required.
- **Real browser run** — In Chrome, an isolated operator validated and saved the six-task review. Workflow `7a2b353b` completed through Redis and worker `orion` in 2.11 s. The socket delivered 55 events. Three uncached local Qwen2.5 0.5B Q4_K_M calls charged 149 tokens. The verifier confirmed `ledger-reader` and PostgreSQL 17 from the two fixture files. The performance guarantee and model suggestion stayed unresolved. This is one measured execution.
- **Failure and recovery** — On a warm repeat, three cache hits used zero tokens. The controlled failure uses a custom claim to bypass cache and a one-token budget. The monitor showed a failed attempt and a `TOKEN_BUDGET` dead letter. A separate owner check covered signup, the operator gate, draft revision two and cancellation while waiting for a worker. Interrupting the socket yielded successful REST replay after sequence 6 and a resumed socket at the same cursor. The same browser test also passed with the simulated adapter. The report and monitor fit a 390-pixel viewport without page overflow.

### Limits

A single API process checks PostgreSQL for events. The stream and REST reads can briefly lead or lag each other. Operator views refresh periodically. Canvas positions live in the current page. The review targets the bundled fixture. Real inference requires a configured local model. The walkthrough used Chrome and synthetic accounts in the isolated test database. Temporary operator accounts were disabled and their credentials removed. Public deployment and further phase work remain outside this delivery.

## Phase 6 · Fault tolerance and workflow recovery

Started at synchronized `cc1b722` after checking the [Phase 5 hosted run](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52887287930) and rerunning all 148 baseline tests. The repository-local Git identity is unchanged.

1. **Durable retries** — Added migration `0007`, an admission-time retry policy, per-generation agent receipts, persistent schedules and classified attempt outcomes. The local heap and distributed sweep both promote due tasks through the existing READY transition. The first 26 focused tests passed, including two worker dispatches for one retried task, single join release and conservative inference accounting. Next, restore active checkpoints on startup and expose terminal failures.
2. **Checkpoint recovery and dead letters** — `0c15547` passed [hosted CI](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52890182316). Added startup reconciliation, owner-scoped failure history, a separate redelivery draft for exhausted transient work and operator metrics. Both databases reached `0007` with no drift. All 42 unit and 115 integration tests passed, including recovery with reserved tokens, cancellation during backoff, concurrent promotion, Redis stream loss and owner isolation. Next, interrupt a live API process and verify the worker lease across the restart.
3. **Restart demonstration** — `0e28aee` passed [all 14 hosted steps](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52890861296). A [real API process restart](docs/DEMO_WORKFLOW.md) preserved both the completed planner and a live worker lease. Workflow `8018136e-9a44-4d02-ab64-3e7227c3133b` reached COMPLETED with six original attempts and six winners. Eleven focused integration checks passed, including persisted backoff after graph expansion, recovery at the exact token limit and idempotent repair of missing dispatch intent. Next, verify the complete suite and publish the operating limits.
4. **Final verification** — `2ccfbf0` includes the isolated restart harness, raw observation and additional regression cases. The closing documentation commit records the verified behavior, API and deployment boundaries. Compare the [hosted workflow history](https://github.com/prateekshukla0918/InferenceGrid/actions/workflows/backend.yml) with `git log --oneline cc1b722..HEAD` and `git ls-remote origin refs/heads/main`.

### Phase 6 verification record · 31 December 2026

- **Local verification** — All 160 tests passed, comprising 42 unit and 118 integration tests. The 148 Phase 5 cases are unchanged. Both PostgreSQL databases are at `0007` without drift. Locked sync, Ruff lint and format, strict mypy, documentation checks and the dependency audit passed. No known vulnerabilities or adverse statuses were reported across 47 packages. No dependency or infrastructure additions.
- **Recovery evidence** — A controlled kill and replacement of the API restored the checkpoint in 4.954 ms of reconciliation work. From termination, readiness was observed at 477.834 ms, renewal of the same worker attempt at 526.308 ms and completion at 1,277.012 ms. A separate database read confirmed one recovery event, the same planner winner, all six original generations and six context revisions. This was a deterministic fixture review with real processes, PostgreSQL and Redis. The [demonstration](docs/DEMO_WORKFLOW.md) records the exact scope.
- **Safety** — The [retry and restart rules](docs/WORKFLOW_LIFECYCLE.md) preserve committed results, deadlines and generation fences. Simulated provider failure tests separately verify charges and reservation revocation. At the exact 2,144-token allowance, interrupting a reserved local call consumed that allowance once and prevented another generation. The [API](docs/API.md) exposes retry timestamps, attempt history, dead letters and operator measurements.

### Limits and next work

Recovery assumes a single control plane, intact PostgreSQL and the same backend and pool. Long outages may require fresh worker sessions. Deadlines and retry limits still apply. Broker redelivery and repeated computation are possible. Exactly-once external effects require independent idempotency. A timed-out provider can incur the full reservation. Manual redelivery creates a separate draft for the full graph and requires a new explicit start.

Stop at Phase 6. After separate authorization, [Phase 7](ROADMAP.md) starts with owner-scoped graph, timeline and report views, operator-only worker metrics, authenticated event delivery and replay from the last sequence. Verify reconnect gaps, duplicate events, authorization changes and cancellation before the browser walkthrough. No dashboard implementation has started.

## Phase 5 · Intelligent inference

Started from synchronized `c1c9ce1`. All 134 existing tests passed before edits. Git identity is unchanged.

1. **Provider and registry** — Added a configuration-backed allowlist, revision health checks, resource and capability filters, latency and cost ordering, structured responses and an async loopback Ollama adapter. All 40 unit tests and static checks passed. A private Ollama instance with Qwen2.5 0.5B Q4_K_M returned both fixture declarations and a measurement suggestion in direct probes. These probes precede workflow integration. Next, enforce reservations, ownership and execution fences around each call.
2. **Accounting and worker integration** — `cc1bf66` passed [hosted verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52775080075). Both databases reached `0006` without drift. All 41 unit and 107 integration tests, formatting, lint, strict typing, documentation and locked audit passed. A live pilot exposed an early flush while a sibling held a reservation. Corrected the winner transition and repeated the two-worker review with three real calls, 149 reported tokens and three subsequent cache hits. Next, verify the published runtime and measure fresh pairs.
3. **Publication and live verification** — `bfb6326` added the transactional ledger and `31882c4` integrated workers and authenticated reads. The combined milestone passed [all 14 hosted steps](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52776632035). The final milestone publishes the reproducible benchmark, raw samples, operating instructions and verification record.

### Phase 5 verification record · 31 December 2026

- **Local checks** — 148 tests passed, including all 134 original cases, with 41 unit and 107 integration tests. The added cases cover model selection, isolation, provider failures, fallback, budget enforcement, two independent workers, cancellation and lease loss. Locked sync, Ruff, strict mypy, documentation checks and dependency audit passed. Development and test PostgreSQL are at `0006` without drift.
- **Real inference** — With caching off, the authenticated two-worker review `da26ad1b-1485-4123-a4ed-424b8a8bd117` completed three local Ollama calls and reported 149 tokens. A second owner received 404 for the ledger. Operator access returned 403 for an ordinary owner. The verifier checked `ledger-reader` and PostgreSQL `17` from the fixture independently. No performance guarantee was verified.
- **Measurement** — Three [paired reviews](docs/BENCHMARKS.md) on an 8 GiB M3 reduced median elapsed time from 771.092 to 503.001 ms. Each repeated review used three cache hits and zero new tokens. The [setup guide](docs/INFERENCE.md) pins the Qwen2.5 0.5B Q4_K_M digest. Hosted checks use deterministic adapters and require no model download.
- **Publication** — Use `git log --oneline c1c9ce1..HEAD` to identify the closing benchmark commit and match it to the [hosted workflow history](https://github.com/prateekshukla0918/InferenceGrid/actions/workflows/backend.yml). Compare `git rev-parse HEAD origin/main` with `git ls-remote origin refs/heads/main`.

### Limits and next work

One trusted control plane gates one generation at a time. Caching is opt-in for approved fixture requests. Model preferences are configured estimates. Only one revision was downloaded, so fallback was verified with test adapters. Unknown usage incurs the full reservation. [ADR-018](docs/DECISIONS.md) explains the trade-offs and deferred native batching.

Stop at Phase 5. Recovery of stranded reservations, persistent retries and checkpoint reconciliation remain planned for [Phase 6](ROADMAP.md). No Phase 6 work has started.

## Phase 4 · Distributed execution

Started 30 December 2026 from synchronized `273c5bc`. Before editing, all 106 existing tests, four local DAG demonstrations and two HTTP smoke checks passed. Repository-local Git identity is unchanged.

### Verified milestones

1. **Broker and persistence** — Built isolated Redis 8.12.2 with separate private development and test sockets. Verified group creation, typed dispatch, pending reclamation and acknowledgement. Both databases reached `0005` without drift. A rollback-only populated upgrade preserved a Phase 3 winner and context. All 37 unit and 76 integration checks passed along with formatting, lint, strict typing, documentation, Actionlint and dependency audit. Next, connect durable dispatch, worker authentication and leases to the scheduler.
2. **Distributed runtime** — `c3299ef`, `9140828` and `9a3453d` passed [all 14 hosted steps](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52765604528). Connected transactional outbox, priority relay, capacity controls, worker sessions, heartbeats, lease fencing and bounded reissue to the existing scheduler. All 37 unit and 95 integration checks passed, including eight independent-process scenarios. The live distributed API exposed 31 public operations and completed workflow `81875f60-fc21-4cf6-9924-1ea29541bcde` with six winners and 55 events. A second owner was denied. Next, check hosted process tests, measure one and two workers and document the operating limits.
3. **Process verification and instrumentation** — `b23cd0b`, `5295fb9`, `32d80fd` and `cf53b36` passed [all hosted checks](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52767347459). Repeated the eight process cases and measured both pilot configurations. Moved test entry points into `apps/demos` to keep HTTP wiring outside the shared library. Next, measure five paired samples from a clean commit and publish the results, operating guide and final checks.
4. **Measurements and final regression** — At clean `8a45f7f`, five alternating pairs measured 569.658 ms median with one worker and 513.768 ms with two. `69cb5ed` verifies cancellation with two READY siblings and rejects an old completion after the replacement wins. `860ce67` records the raw samples and interpretation. The complete suite passed 134 tests. The final publication includes the design, operating guide, verification record and Phase 5 boundary.

### Phase 4 verification record · 30 December 2026

- **Scope** — One control plane, independent trusted workers and PostgreSQL authority. The [design](docs/DISTRIBUTED_EXECUTION.md) describes at-least-once delivery, reconciliation, lease expiry and acknowledgement rules. See [ADR-017](docs/DECISIONS.md) for the HTTP boundary and staged completion trade-off.
- **Storage** — Both private Redis instances replied PONG. Both PostgreSQL databases reached `0005` without drift. Revisions `0001`–`0004` are unchanged. Populated rollback-only migration tests passed. No database was reset.
- **Checks** — Locked dependency sync, Ruff lint, formatting over 127 files, strict mypy over 93 source files, Actionlint, 34 Markdown files, 130 links, nine JSON examples and contract checks passed. The audit found no known vulnerabilities or adverse statuses across 47 packages. All 37 unit and 97 integration tests passed, including the original 106 cases.
- **Process verification** — All [five demonstrations](docs/DEMO_WORKFLOW.md), graceful drain, death before claim and death between commit and ACK passed. A killed planner was replaced once with seven attempts and six winners. A failed broker connection and lost publisher confirmation produced one safely handled duplicate. Workflow `3241a389-e2bd-49ca-8645-1d6593233382` retained the planner alone after one executing, two READY and two dependent tasks were cancelled.
- **Compatibility** — Four local DAG scenarios still passed. Local live workflow `2a3b6b58-d108-47dd-8333-705cd38a06bf` produced six winners and 49 events. The two-owner HTTP checks passed in both profiles. Local OpenAPI retained 28 operations. Distributed mode exposed three more operator reads. Internal worker actions remain private.
- **Benchmark** — The [measurement notes](docs/BENCHMARKS.md) accompany `docs/measurements/phase4.json`. All 60 measured task records and both sets of medians were checked. A controlled loss took 2,177.588 ms to replacement claim. This deterministic workload cannot predict inference performance.
- **Publication** — Compare `git rev-parse HEAD origin/main`, `git ls-remote origin refs/heads/main` and `git rev-list --left-right --count main...origin/main`. The closing commit is identifiable with `git log --oneline 273c5bc..HEAD`. Match its SHA to the [hosted workflow history](https://github.com/prateekshukla0918/InferenceGrid/actions/workflows/backend.yml). The two prior verified runs are linked above.

### Limits and next work

The [startup guide](README.md) covers native private services and worker commands. The local API shares a loopback listener with worker endpoints. Keep bootstrap keys and Redis access restricted. Slot coordination assumes a single control plane and one group per pool. AOF can lose recent writes. Reconciliation requires capacity, a live scheduler and time before the workflow deadline. External side effects are outside the database fence. General retries, dead-letter handling and full checkpoint recovery remain Phase 6 work.

Stop at Phase 4. After separate authorization, [Phase 5](ROADMAP.md) should start with a model registry, health checks, explicit fixture and local-provider adapters, token reservation and settlement, then routing and scoped cache measurements. No inference implementation was started.

## Phase 3 · Local DAG orchestration

**Phase 3 complete · 30 December 2026.** Started from synchronized `82db4d3`. The existing 64 tests, static checks, documentation checker, schema checks and dependency audit passed before editing. Repository-local Git authorship was preserved.

### Verified milestones

1. **Graph and persistence** — Implemented adjacency lists, Kahn validation, deterministic heap order, guarded expansion and local state transitions. Applied additive `0004` to both PostgreSQL databases with no drift. All 80 tests passed. An isolated schema preserved populated `0003` data through upgrade, downgrade and re-upgrade. The original Phase 2 example still has 17 messages and four context revisions. Next, connect the task and attempt records to bounded local execution and the agent protocol.
2. **Local orchestration** — `5b6d7e7` and `6ae882f` passed [hosted checks](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52720685423). Added claim-bound assignments, scoped concurrent agent inputs, atomic context publication and planner expansion, incremental join release, cancellation and failure handling. All 92 tests passed. The DAG command exercised completion, independent branch failure, cancellation and generated branches with three overlapping analysis slots. Next, expose the authenticated execution API and verify live HTTP behavior.
3. **API and measurement** — `246fec4`, `074549e` and `d529d77` passed [hosted checks](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52721837023). Added authenticated admission, status, history, attempt inspection, results and cancellation with a lifespan-managed supervisor. Live loopback execution completed six tasks and denied the second owner. All 106 tests passed, including the 64 prior cases with the obsolete OpenAPI prohibition updated to require only the authenticated start route. The benchmark pilot completed five measured pairs. Next, repeat the benchmark on the clean commit, record results and finish documentation and hosted verification.
4. **Published execution API and benchmark** — `d9eedc0` and `9e85260` passed [hosted verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52722720403). All 13 [job steps](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52722720403/job/163172247819) succeeded. Final documentation records local execution, observed evidence and performance, interview questions and the Phase 4 boundary.

### Verification record

- **Regression and static checks** — 32 unit and 74 PostgreSQL integration tests passed, 106 total. The previous 64 test cases remain, with the health/OpenAPI check changed from forbidding all start routes to requiring exactly one authenticated start operation and no internal controls. Ruff lint and formatting passed on 107 files. Strict mypy checked 73 source files. The documentation checker covered 33 Markdown files, nine JSON examples, 26 requirements and three lifecycle maps. Actionlint passed. The locked dependency audit reported no known vulnerabilities or adverse project statuses in 46 packages.
- **Storage** — Both databases reached `0004` without schema drift. Rollback-only schemas verified clean migration cycles and populated upgrades. Revision `0003` users, agents, capabilities, workflows, context and messages survived. All three prior migration files remain unchanged. No development or test database was reset.
- **Execution** — The [four scenarios](docs/DEMO_WORKFLOW.md) ran again on the published code. The static review completed with 6 attempts, 26 messages, 49 events and 6 context revisions. Controlled failure preserved independent branches, cancellation retained only the planner output and expansion added three authorized branches. The tests verified all child claims followed successful parents, concurrent duplicate claims had one winner, rollback preserved the previous graph and late output could not overwrite cancellation.
- **HTTP** — Live loopback readiness and 28 HTTP operations were inspected. The original two-account smoke test passed. Workflow `d436815c-1fbe-4fc7-8903-a07338aa63dd` completed via the live API with six successful attempts and 49 events. The second account could not start, cancel or inspect the run. A repeated start key did not duplicate execution.
- **Benchmark** — At clean `9e85260`, five alternating measured pairs on an Apple M3 showed median elapsed times of 496.319 ms for one slot and 347.941 ms for three slots. The [measurement record](docs/BENCHMARKS.md) covers the 50 ms simulated wait, queue times, claim overhead, process CPU and memory limitations. The measurements apply only to this synthetic local workload.
- **Publication** — The implementation and benchmark are on main. Use `git log --oneline 82db4d3..HEAD` to identify the final documentation commit, `git rev-parse HEAD origin/main` and `git ls-remote origin refs/heads/main` to compare tips, and `git rev-list --left-right --count main...origin/main` to check divergence. See the [hosted run history](https://github.com/prateekshukla0918/InferenceGrid/actions/workflows/backend.yml).

### Reproduce locally

Use the [first-time setup](README.md) if the private cluster has not been provisioned. The demonstration, tests, benchmark and HTTP checks retain synthetic records in the test database.

```sh
sh scripts/postgres.sh status || sh scripts/postgres.sh start
uv sync --locked
uv run --locked alembic upgrade head
IG_ENV=test uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
IG_ENV=test uv run --locked alembic current
IG_ENV=test uv run --locked alembic check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked python scripts/check_docs.py
uv run --locked pytest -q tests/unit
IG_ENV=test uv run --locked pytest -q tests/integration
go run github.com/rhysd/actionlint/cmd/actionlint@v1.7.9 .github/workflows/backend.yml
uv audit --locked
IG_ENV=test uv run --locked python -m inferencegrid.orchestration.demo
IG_ENV=test uv run --locked python scripts/dag_benchmark.py
IG_ENV=test uv run --locked python -m apps.api.main
```

While the server is running, execute `uv run --locked python scripts/smoke.py` and `uv run --locked python scripts/dag_smoke.py` in a second terminal. Stop the API with Ctrl+C.

### Limits and handoff

The scheduler runs in one process, with one physical attempt per task, deterministic role implementations, a single approved expansion template, a 64-message budget and a four-slot process ceiling. The original Phase 2 command remains available for compatibility. A hard interruption may leave durable nonterminal state. Inspect and cancel abandoned runs following the [lifecycle guide](docs/WORKFLOW_LIFECYCLE.md). No automatic recovery, distributed delivery or model inference is claimed.

**Stop at Phase 3.** After separate authorization, Phase 4 should introduce authenticated worker identities, transactional dispatch, Redis Streams delivery, leased generation claims, heartbeats, reclamation and duplicate, stale-worker and shutdown tests.

## Phase 2 · Multi-agent collaboration

**Phase 2 complete · 30 December 2026.** Began from verified `9ae3e83` with a clean checkout, the established repository-local author, and local and remote main synchronized. All 34 Phase 1 tests, dependency audit, migration checks, documentation checks and the HTTP smoke test passed before editing.

### Verified milestones

1. **Registry** — Added immutable agent revisions, capability indexes, role and tool policies, owner-scoped discovery and REST management. Upgraded both private PostgreSQL databases to `0002` with no Alembic drift. Ruff, strict mypy and all 42 tests passed. Next, add typed messages, persisted receipts and optimistic context checks.
2. **Messaging and context** — Registry commits `beccd48` and `ff3bef5` reached main and passed [hosted verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52685410928). Added typed envelopes, the fixture-only provider boundary, owner-bound message and context projections, role and causal checks, deduplication and version-checked PostgreSQL writes. Both databases are at `0003`. All 50 tests passed, including a populated `0001` upgrade and a concurrent stale-context rejection. Next, bind the restricted fixture tools and four role implementations to the local transport and verify the demonstration.
3. **Local collaboration** — `e7b2dd6`, `70fa207` and `1090a1b` passed [hosted verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52686144500). Added bounded delegation, four deterministic role implementations, a restricted fixture reader and the demonstration. All 62 tests passed. Two distinct analysts raced at revision 1, one conflicted and a validated retry preserved both outputs. A separate process recovered all 17 receipts and four revisions for `87560897-6e33-4c25-9d5e-364a89ab9dc8`. Two declarations were verified and the regional deployment claim remained unresolved. Next, check hosted CI, finish documentation and repeat the full verification suite.
4. **Evidence and observability checks** — `475f539`, `f56b47f` and `11514ab` passed [hosted verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52716067938). Added host validation of submitted verdicts, stronger evidence binding and separate CLI logs. All 64 tests passed, including rejection of a deliberately unreliable verifier and candidates missing one required skill or grant. For `a2075aad-aeb3-4b92-b294-eef876a39a56` a second process compared the committed report, versions and 17 receipts against the demonstration output. All 25 structured records shared one correlation ID. Next, confirm this push and publish the checked documentation.
5. **Publication** — The implementation through `a74c1fc` is synchronized with GitHub main. [Backend verification](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52717186264) passed all 13 steps on that commit, including migrations and all regression tests. The final documentation covers local operation, protocol and trust boundaries, decision records, interview questions and the Phase 3 handoff.

### Final local verification · 30 December 2026

All 64 tests passed on Python 3.12 with PostgreSQL 17. The 17 unit and 47 integration cases include the original 12 unit and 22 integration cases and 30 additional checks. The Phase 1 migration and tests are intact. The populated upgrade preserved the account, session epoch and draft. The disposable schema cycle reached head, downgraded and upgraded again. Both local databases reported `0003 (head)` with no drift.

Ruff passed lint and formatting on 93 files. Strict mypy passed on 59 source files. The documentation checker validated 33 Markdown files, nine JSON examples, 26 requirements across 10 phases and all three lifecycle maps. The current registration, discovery and delegation examples also passed runtime schema validation. Actionlint passed. The locked audit found no known vulnerabilities or adverse project statuses among 46 packages. The wheel included both fixture files and the runtime modules. The tracked-file scan found no generated private settings, credential patterns or trailing whitespace.

The live loopback API exposed 20 operations on 15 paths. Registration, login, session checks, draft creation, read, update, deletion, foreign denial and revoked-cookie replay passed. Integration tests independently covered registry ownership, cross-workflow isolation, CSRF, causal routing, a two-writer race, rejected patches, cancellation, budget exhaustion, verifier tampering and recovery in a fresh Python interpreter.

### Reproduction

Run after the first-time [local setup](README.md). Use the checkout-local PostgreSQL server and separate test environment. The workflow linter also requires Go.

```sh
sh scripts/postgres.sh status || sh scripts/postgres.sh start
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked python scripts/check_docs.py
uv run --locked alembic current
uv run --locked alembic check
IG_ENV=test uv run --locked alembic current
IG_ENV=test uv run --locked alembic check
uv run --locked pytest -q tests/unit
IG_ENV=test uv run --locked pytest -q tests/integration
go run github.com/rhysd/actionlint/cmd/actionlint@v1.7.9 .github/workflows/backend.yml
uv audit --locked
uv build --wheel --out-dir .local/phase2-wheel
IG_ENV=test uv run --locked python -m inferencegrid.agents.demo > .local/phase2-demo.json 2> .local/phase2-interactions.jsonl
IG_ENV=test uv run --locked pytest -q tests/integration/test_collaboration.py -k persisted_demo
```

For live HTTP verification run `IG_ENV=test uv run --locked python -m apps.api.main`, then `uv run --locked python scripts/smoke.py` from a second terminal. Stop that API with Ctrl+C. Inspect the [demonstration](docs/DEMO_WORKFLOW.md) for the observed declarations, unresolved hypothesis and commands to display the report directly.

Use `git log --oneline 9ae3e83..HEAD` to identify the implementation and this documentation commit. Check `git rev-parse HEAD origin/main`, `git ls-remote origin refs/heads/main` and `git rev-list --left-right --count main...origin/main` for matching tips and zero divergence. Each milestone used a fast-forward push on main. The final documentation run is available in the [hosted verification history](https://github.com/prateekshukla0918/InferenceGrid/actions/workflows/backend.yml).

### Limitations and next tasks

The host uses a fixed sequence, deterministic rules, one delegation level and two bundled files. Each demo leaves a synthetic owner and draft in the selected local database. Context is append-only per interaction with explicit retries on stale versions. The in-process transport has no distributed delivery or execution guarantee. The provider adapter is a test double. No real model, general repository intake, scheduler, distributed worker or dashboard has been implemented.

**Stop at Phase 2.** With separate authorization, Phase 3 should introduce graph admission and cycle rejection, dependency and priority handling, durable tasks and attempts, bounded local execution, lifecycle APIs, cancellation and failure policies. Exercise diamond joins, races, budgets and slot limits before any distributed work.

## Phase 1 · Backend foundation

**Phase 1 complete · 30 December 2026.** Published to `main` from the Phase 0 baseline `42c88b2`. Local checks and hosted GitHub Actions passed. Git author settings were applied to this repository only.

### Local operation

Check the private PostgreSQL cluster with `sh scripts/postgres.sh status`, start it if needed and run `uv run --locked python -m apps.api.main`. Draft editing and deletion follow ADR-011. Session and deployment choices follow ADR-012.

### Publication milestones

The implementation was split without changing the staged source tree. The final local pass on 30 December 2026 repeated the locked installation, Ruff lint and formatting, strict mypy, documentation checks, Alembic drift checks in both databases, 34 tests, actionlint and the dependency audit. An additional loopback smoke run on the test database passed for the 11-operation API.

| Commit | Scope |
| --- | --- |
| `c2f8084` | Python package layout and reproducible tooling |
| `3dc59bf` | Local PostgreSQL provisioning, ORM and initial migration |
| `79fd8b3` | Passwords, signed sessions, revocation and request dependencies |
| `052077d` | Draft ownership, creation replay and revision guards |
| `1be7f3d` | FastAPI lifespan, routing, health and error handling |
| `3897919` | Unit, integration and HTTP verification |
| `b5e956c` | GitHub Actions with an isolated PostgreSQL 17 service |
| `adfb8c9` | Setup guide, implementation contracts, decision records and verification milestones |

GitHub confirmed the fast-forward to `adfb8c9bc04c5d26ba548689ea52094e4fc43317` on `main`. Local HEAD, the remote branch and the tracking ref matched with zero divergence. All original staged files except this updated progress record matched the pre-publication snapshot byte for byte.

[Hosted Backend verification run 52680855961](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52680855961) completed successfully for that exact commit. The [PostgreSQL job](https://github.com/prateekshukla0918/InferenceGrid/actions/runs/52680855961/job/163034328563) passed all 13 steps, including locked installation, source and documentation checks, unit tests, the disposable database migration round trip and integration tests. No CI fixes were necessary. The local totals were 12 unit and 22 integration tests, with zero failures.

The follow-up commit records these results. Identify it with `git log -1 --format=%H -- PROGRESS.md` and compare `git rev-parse HEAD` with `git ls-remote origin refs/heads/main` for the latest synchronization check.

### Limitations and next work

This release targets a trusted local environment. Rate limits are per process, logout revokes all devices, and deleting an unstarted draft removes its events. Graph storage does not establish scheduling eligibility. No public deployment or performance claim is made.

The Phase 2 work authorized after this handoff is recorded above. Scheduling and distributed execution remain deferred.

### Verified milestones

1. **Tooling** — Python 3.12.16 and uv 0.13.13 created the locked environment. Imports for both packages, FastAPI and psycopg passed. Ruff lint and format checks, strict mypy on the initial modules and the Phase 0 documentation checker passed. Next, provision the isolated development and test databases and verify migrations.
2. **Persistence and API foundation** — Provisioned a private PostgreSQL 17.12 cluster with peer authentication and distinct dev/test roles and databases. Revision `0001` applied to both. Downgrade to base and re-upgrade passed on the empty test database. `alembic check` found no drift. Lifespan-backed HTTP checks returned 200 for live and ready and a correlated 404 for an unknown route. Next, implement session and owner-scoped draft endpoints.
3. **Authentication** — Four PostgreSQL-backed tests passed for normalized registration, Argon2id storage, login, protected session access, expired credentials, origin and CSRF checks, and logout across devices. Next, verify draft ownership and persistence.
4. **Owner-scoped workflows and infrastructure** — Draft create, history, retrieve, patch and delete passed integration checks, including duplicate submissions, stale edits, foreign owners, event correlation and fresh lifespans. All 12 unit and 22 PostgreSQL integration cases passed, including a transactional clean-schema migration cycle and bounded readiness failure.
5. **Delivery checks** — Started Uvicorn on loopback, verified the OpenAPI document and ran the HTTP smoke script against the development database. Both synthetic accounts logged out. Foreign access returned 404 and a replayed cookie returned 401. Stopped the HTTP server afterward. The pinned GitHub workflow passed actionlint 1.7.9 locally and the hosted checks recorded above.
6. **Clean-install and failure drills** — Repeated setup from a temporary copy containing only intended repository files. Both new databases migrated without drift. Ruff lint and formatting, strict mypy (36 files), 12 unit and 22 PostgreSQL tests passed. An independent non-editable install passed all 34 tests. Live HTTP readiness went 200 → 503 → 200 across a database restart while liveness stayed 200. Two distinct Uvicorn processes returned identical stored draft contents with the same valid session.
7. **Review** — The documentation checker verified 33 Markdown files, 64 relative links, 6 JSON examples, roadmap coverage and lifecycle reachability. `uv audit --locked` reported no known vulnerabilities or adverse statuses among 46 packages. Screened all 79 candidate files for secret patterns and the four generated private URL/key values. No matches remained after replacing a fixed test canary with a random value. These checks do not constitute a production security assessment.

## Phase 0 · Architecture and project initialization

**Complete.** The design and project foundation were published on `main` before Phase 1 began.

Assessment date — 30 December 2026, Asia/Kolkata. The workspace contained no checkout. The requested GitHub remote advertised no branches or prior commits. Cloning into the empty directory established `main` and `origin` at [prateekshukla0918/InferenceGrid](https://github.com/prateekshukla0918/InferenceGrid). No existing files or history were replaced.

### Completed work

- Created the monorepo boundaries, safe environment template, ignore rules and contributor conventions.
- Defined MVP acceptance, deferred features, ten ADRs, seven architecture diagrams, the lifecycle, agent protocol, PostgreSQL schema and versioned API.
- Designed inference, security boundaries, the eight-role demonstration, benchmarks, interview guide and ten-phase roadmap. Added a standard-library documentation check.

### Environment and known prerequisites

Observed on the target host. No local services were started, accounts provisioned or system-wide packages installed.

| Area | Observation | Action for later phases |
| --- | --- | --- |
| Host | Apple M3 arm64, 8 cores, 8 GiB RAM, macOS 27.2.1, approximately 196 GiB disk available at inspection | Prefer native services and one worker slot. Measure memory before increasing concurrency or loading a model. |
| Python | Default 3.15.3, Python 3.12.16 also present, pip 26.3, uv 0.13.13 | Select 3.12 explicitly in P1. Poetry is unnecessary. |
| Client tools | Node.js 26.14.0, npm 11.21.3, pnpm 12.26.0 | Verify and pin compatible client versions before use. Yarn and Corepack are absent and unnecessary. |
| Git | Git 2.54.0, macOS credential helper, no GitHub CLI or configured Git author | Used a neutral per-command author to keep the default host identity private. No global Git settings changed. |
| Native services | Homebrew 7.0.21, PostgreSQL 17.12 installed, no response on loopback 5432 | Start or provision an isolated development database in P1. Do not reuse unrelated data. |
| Redis | Server and CLI absent from PATH, connection refused on 6379 | Install Redis 7+ or configure a compatible Compose service before P4. |
| Containers | Docker CLI 29.10.2, Colima 0.10.3 stopped, default daemon unavailable. Standalone `docker-compose` 5.8.1 present, `docker compose` subcommand unavailable | Optional. Start a dedicated engine and verify the standalone command or configure the plugin if choosing containers. |
| Ollama | Client 0.40.22 installed, no server on 11434. Model inventory unverified. | In P5 start the service and select a small pinned artifact for real local verification. Fixture mode needs neither. |

### Architectural baseline

A modular FastAPI control plane owns a custom DAG scheduler. Independent workers claim Redis Streams deliveries under PostgreSQL leases. The dispatch outbox and guarded outcome writes address duplicate delivery. Start with an explicit test adapter and a separate genuine Ollama path. The [decision records](docs/DECISIONS.md) explain the alternatives and triggers for change.

### Phase 0 verification

The following checks ran against the Phase 0 documents on 30 December 2026. They check the design and repository content. No runtime behavior is inferred.

| Check | Actual result |
| --- | --- |
| Scope and traceability | Passed. The Python 3.12 checker mapped 18 functional and 8 non-functional requirements to one primary phase each and found all six planning fields in phases 0–9. All 10 ADRs include the seven required decision fields. |
| State machines | Passed structural checks. The workflow has 7 reachable states and 9 edges, task 8 and 12, attempt 6 and 5. Terminal sets match the text, no terminal has an outgoing edge and every state can reach a terminal. Reviewed duplicate claims, deadline precedence, cancellation, retry and join semantics manually. |
| Contract and schema review | Checked 31 unique REST method/path pairs, internal access rules, owner-scoped workflow routes, the WebSocket topics and the API projection map against 14 entities including the outbox. Checked ER membership, example message causation and API cursor, mode, deadline and node counts. Clarified token settlement, shared provider slots and redispatch headroom during review. No SQL or HTTP tests ran. |
| Documentation | Passed `python3.12 scripts/check_docs.py` and an independent Markdown parser check across 33 Markdown files, 58 relative file links, 29 tables and 6 JSON examples. Local link targets exist. External URL availability was outside the link check. |
| Diagrams | Mermaid 11.17.2 parsed 9 of 9 diagrams, including 7 architecture views, the ER diagram and the demo DAG. Also checked the four-way join and pending scenario labels. This was syntax validation without a visual rendering test. Parser dependencies were installed in an isolated temporary directory. |
| Resource fit | Design review passed for the inspected 8 GiB target with native services, one worker slot, one shared local inference slot, finite inputs and a model-free fixture path. Real peak memory and model fit remain unmeasured. |
| Git and sensitive data | Reviewed the 36 intended files. No sensitive filenames or common credential patterns detected. Credential fields in `.env.example` are blank. Eight ignore probes passed. Staged whitespace checks passed on the design commits. Pattern checks cannot rule out every possible secret. |
| Runtime and measurements | Not run. All three demonstration scenarios and all five benchmark comparisons are pending. |

### Git publication record

The initial non-force push created `origin/main`. On 30 December 2026, `git ls-remote --symref origin HEAD refs/heads/main` returned `aab0f0cc4ae2632d72d518755d9fa80a7f5f4174` for both HEAD and the branch. This matched the local commit and tracking ref. The working tree was clean. The following commits comprise that verified foundation, oldest first.

- `be98955` — Monorepo structure, ignore rules and configuration template
- `7293ade` — Requirements, architecture, decisions and interview guide
- `18f1cb9` — Agent protocol and lifecycle
- `695f7ff` — PostgreSQL schema and API contracts
- `a5213f6` — Inference strategy and security boundaries
- `c943e12` — Demonstration and benchmark protocol
- `69c1de6` — Cross-contract accounting and recovery refinements
- `aab0f0c` — Roadmap, standards, repository guide and verification

This follow-up records that publication. Retrieve the receipt commit with `git log -1 --format=%H -- PROGRESS.md`. Use `git rev-parse HEAD` and `git ls-remote origin refs/heads/main` to compare the current tips. The full foundation passed `git log --check`, `git fsck --full` and a credential-pattern review of every historical blob and commit message. No Phase 0 blocker remains.

### Original Phase 0 handoff

At the end of Phase 0 no runtime, provider, migration, integration, browser, security or performance test had run. Demo scenarios and benchmark comparisons remain pending. No paid account or GPU is required.

The approved [Phase 1](ROADMAP.md) work is recorded above. Worker and model services remain deferred until their phases.
