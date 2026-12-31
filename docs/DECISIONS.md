# Architecture decision records

Status for ADR-001 through ADR-010 — accepted for design in Phase 0, pending implementation and measurement. Preserve superseded records and link successors. The constraints are a local 8 GB machine, a small codebase, no required paid services, and transparent workflow semantics.

## ADR-001 · Backend language and HTTP framework

- **Context** — Agent validation, local inference and asynchronous HTTP need shared types across API and workers.
- **Selected approach** — Python 3.12, FastAPI, Pydantic and an ASGI server. Use TypeScript in the browser.
- **Alternatives considered** — Node.js with Fastify or NestJS would share language and tooling with the client. A separate Python model service would add a boundary.
- **Advantages** — One Python distribution can host model adapters, domain rules, validation and test fixtures. Generate API descriptions from schemas.
- **Disadvantages** — Two language toolchains and a risk of blocking Python's event loop with CPU work.
- **Trade-off** — Maintain a versioned wire contract between languages to keep worker and inference dependencies together.
- **Revisit when** — Profiling shows gateway overhead dominates after blocking work is isolated, or team and adapter requirements favor one language end to end.

## ADR-002 · Process boundaries

- **Context** — HTTP, graph transitions and dispatch must agree on state. Slow tasks should survive an API restart where possible.
- **Selected approach** — A modular monolith for the control plane with independently launched worker processes sharing a Python package.
- **Alternatives considered** — A single process for everything, or microservices for agents, scheduling, persistence and inference.
- **Advantages** — One transaction boundary for state changes, simple local startup and separate scaling for execution.
- **Disadvantages** — Control modules share a failure domain. Workers and API require compatible releases.
- **Trade-off** — Accept shared deployment for control modules to avoid network coordination on every transition.
- **Revisit when** — Measured resource isolation, independent deployment or regulatory boundaries require extracting a specific module.

## ADR-003 · Concurrency

- **Context** — Most waits involve HTTP, Redis and PostgreSQL. Large source parsing or model computation can monopolize a loop.
- **Selected approach** — AsyncIO for I/O, bounded task groups, semaphores and cancellation. Isolate CPU work in a worker process or external model backend.
- **Alternatives considered** — Thread per request, bounded thread pools for all calls, or process per task.
- **Advantages** — Explicit deadlines and inexpensive concurrent waits with visible admission limits.
- **Disadvantages** — Blocking libraries stall unrelated work. Cancellation requires cleanup and testing.
- **Trade-off** — Permit a small thread pool for unavoidable blocking I/O while keeping task and connection counts bounded.
- **Revisit when** — Event-loop lag or CPU profiles show persistent contention on representative workloads.

## ADR-004 · Task transport

- **Context** — Disconnected workers must recover missed work and inspect unacknowledged deliveries.
- **Selected approach** — Redis Streams with consumer groups, explicit acknowledgements and pending-entry recovery. Use Redis 7+ as the proposed baseline.
- **Alternatives considered** — [Redis Pub/Sub](https://redis.io/docs/latest/develop/pubsub/) drops messages a subscriber misses. RabbitMQ offers rich broker routing. Kafka suits long replay and partitioned logs.
- **Advantages** — One local Redis service covers dispatch and temporary caches. [Idle entry reclamation](https://redis.io/docs/latest/commands/xautoclaim/) supports recovery scans.
- **Disadvantages** — Retention, duplicate handling, backlog limits and cross-store consistency remain application responsibilities.
- **Trade-off** — Use one simple worker pool and a PostgreSQL outbox, accepting application reconciliation to reduce local broker overhead.
- **Revisit when** — Routing needs justify RabbitMQ, long-lived partition replay justifies Kafka, or measured backlog exceeds safe Redis capacity.

## ADR-005 · Authoritative storage

- **Context** — A successful task changes multiple related records and must exclude a second winner.
- **Selected approach** — PostgreSQL with relational constraints, row locks, transactions and JSONB for versioned payloads.
- **Alternatives considered** — MongoDB documents and transactions, or SQLite for local-only use.
- **Advantages** — Enforce ownership links, dependency edges, uniqueness and atomic state plus event writes in one store.
- **Disadvantages** — Requires migrations, a running service and deliberate lock ordering.
- **Trade-off** — Pay modest local setup cost for production-like concurrency semantics. Keep mutable state queryable outside JSON blobs.
- **Revisit when** — A measured access pattern needs separate document or analytical storage. Keep one authoritative state writer.

## ADR-006 · Scheduler ownership

- **Context** — Bounded expansion, evidence gates and attempt fencing must be explainable and testable.
- **Selected approach** — Implement graph validation, readiness, priority, transitions and retry policy directly in the shared package.
- **Alternatives considered** — LangGraph, CrewAI, AutoGen, or a general workflow platform such as Temporal.
- **Advantages** — Exact control over policy, checkpoint boundaries and failure injection with no external orchestration runtime.
- **Disadvantages** — The project owns correctness, recovery, maintenance and operational tooling.
- **Trade-off** — Limit MVP plans to small approved templates to keep a custom scheduler verifiable.
- **Revisit when** — Long-running durable timers, workflow version migration or operational burden exceed the team's capacity. Preserve independent core scheduling unless the project mandate changes.

## ADR-007 · Inference providers

- **Context** — Development must be possible offline without bills. Real execution must be identifiable.
- **Selected approach** — Explicit deterministic test mode and a genuine local Ollama adapter. Optional remote adapters require separate consent and policy.
- **Alternatives considered** — Cloud-only APIs or loading inference libraries inside each worker.
- **Advantages** — Cheap reproducible tests, one local model server and a controlled data boundary.
- **Disadvantages** — Local quality, fit and speed depend on the selected model and hardware.
- **Trade-off** — Preserve provenance and refuse unavailable real runs, even when a fixture could return a plausible response.
- **Revisit when** — A measured workload cannot meet quality or memory limits locally and a remote data policy has been approved.

## ADR-008 · Live updates

Superseded for the Phase 7 dashboard by ADR-019.

- **Context** — One dashboard needs multiple filtered event topics, cursor replay and changing subscriptions.
- **Selected approach** — WebSockets for multiplexed subscriptions, REST for mutations and history.
- **Alternatives considered** — Server-Sent Events with reconnect IDs or periodic REST polling.
- **Advantages** — A client can revise topic filters and acknowledge progress over one connection.
- **Disadvantages** — Explicit reconnect, origin checks, session revocation and slow-client handling are required.
- **Trade-off** — Accept connection management for interactive subscriptions, preserving a stateless polling fallback.
- **Revisit when** — The UI only consumes a single one-way feed, or operational data shows socket management outweighs multiplexing.

## ADR-009 · Deployment

Updated for the release by ADR-020.

- **Context** — Running a cluster would compete with models and the desktop for limited memory.
- **Selected approach** — Native processes with optional Docker Compose for repeatable local services. Keep the model on the host.
- **Alternatives considered** — Kubernetes, including a local cluster, or native installations only.
- **Advantages** — Straightforward service configuration and resettable integration environments without a control plane.
- **Disadvantages** — A container VM still costs memory. Compose does not manage multi-host failover.
- **Trade-off** — Document both native and Compose paths and verify their configuration against the same service versions.
- **Revisit when** — Multi-host scheduling, rolling deployment or automatic replacement becomes a measured need.

## ADR-010 · Delivery and idempotency

- **Context** — A relay can crash after publishing, or a worker can die after committing but before acknowledging.
- **Selected approach** — Design for at-least-once delivery with durable outbox reconciliation, generation checks, leased attempts, single-winner result commits and post-commit acknowledgements.
- **Alternatives considered** — Acknowledge before execution for at-most-once delivery, or rely on broker-level exactly-once processing.
- **Advantages** — Retry after process loss while preserving one logical result and a complete attempt history.
- **Disadvantages** — Duplicate computation and even duplicate provider charges remain possible. Handlers need stable keys.
- **Trade-off** — Separate the database guarantee from external effects. Require downstream idempotency or explicit reconciliation for any future write tool.
- **Revisit when** — A specific external system offers transactional integration or a non-repeatable side effect requires a different compensation protocol. Never infer end-to-end exactly-once execution from a transport guarantee.

## ADR-011 · Phase 1 draft mutations and scope

- **Context** — The original API describes creation, history and eventual execution. Phase 1 also needs safe update and removal before agents or execution exist.
- **Selected approach** — Add PATCH and DELETE for owned CREATED drafts, require a matching revision ETag, and lock the row in the current transaction. Keep the typed graph as JSONB. Store one event per creation or update. Physical draft deletion removes its events and creation key.
- **Alternatives considered** — Retain every edit as a new workflow, introduce an archive state, or implement the full task schema immediately.
- **Advantages** — Prevents lost updates, preserves the agreed state machine and lets a developer author graphs before the registry exists.
- **Disadvantages** — Deleted drafts have no audit history. Reusing a deleted creation key can create another draft. A syntactically valid draft can still be ineligible to run.
- **Trade-off** — Defer capability authorization and cycle checks until their execution prerequisites exist. Require fresh validation before any eventual admission.
- **Revisit when** — Audit retention, version history or collaborative editing becomes necessary. Running workflows will require cancellation and retention rules separate from draft deletion.

## ADR-012 · Phase 1 authentication and deployment

- **Context** — The local gateway needs revocable sessions, modest resource usage and PostgreSQL integration tests on an 8 GiB Mac.
- **Selected approach** — Use signed timed cookies with an account epoch, per-session CSRF token and trusted origins. Use native PostgreSQL 17 over a private Unix socket with two databases locally. CI uses a disposable PostgreSQL service.
- **Alternatives considered** — A session row per device, externally issued bearer tokens, or requiring a local container VM for database parity.
- **Advantages** — One lookup checks disablement and revocation. No token material is stored in PostgreSQL. Developers can run all baseline checks without a container daemon.
- **Disadvantages** — Logout revokes all devices. Local peer authentication assumes a trusted OS account. Users must install native PostgreSQL tools.
- **Trade-off** — Keep the original cookie contract and use the same database engine in both environments while accepting different local and CI provisioning.
- **Revisit when** — Device-specific logout, external identity providers, shared hosts or public deployment require different controls.

## ADR-013 · Local agent selection and authority

- **Context** — A draft needs collaboration without user code, an inference runtime or a worker fleet.
- **Selected approach** — Store versioned definitions per owner. Restrict roles to reviewed handlers. Select by mandatory skills and grants, optional coverage, priority and stable UUID. Recheck the pinned version at delivery. Reserve system names for host provisioning.
- **Alternatives considered** — A framework-owned router, user plugins, database-only ranking or random selection.
- **Advantages** — Reproducible choices and explicit authorization can be tested independently of a model or transport.
- **Disadvantages** — Adding a role requires reviewed code and schema changes. A stable winner can monopolize work.
- **Trade-off** — Favor transparent eligibility and predictable outcomes over adaptive ranking. Treat every replaced revision as unavailable to existing pins.
- **Revisit when** — Worker health, queue capacity, a larger catalog or fairness requirements provide evidence for a different ranking policy.

## ADR-014 · Local receipts and optimistic context

- **Context** — The Phase 0 worker proposal assumes a task and attempt already exist. The current host only needs bounded interactions on an owned draft.
- **Selected approach** — Use an interaction UUID, a unique receipt per step and a canonical digest. Store a trusted grant separately from the graph. Require an expected context revision under a workflow row lock and one attributed key per interaction. The host records outcomes and metadata events transactionally.
- **Alternatives considered** — In-memory messaging, a separate store for every context key, premature worker attempts or a distributed queue.
- **Advantages** — A process restart preserves committed evidence and history. A stale writer gets a visible conflict. The original draft lifecycle and ETag remain intact.
- **Disadvantages** — Operations on one workflow serialize. Rechecking up to 64 receipts and rewriting bounded JSONB would be costly for long histories. Deleting a draft removes its evidence.
- **Trade-off** — Accept a single local host, a fixed demonstration sequence and a maximum of one delegation edge under the design ceiling of three. Keep the demo transaction short by restricting tools to two small local reads.
- **Revisit when** — Phase 3 adds executable tasks and Phase 4 needs authenticated worker assignments, durable dispatch and retry semantics. Remote or slow provider work must run outside database locks.

## ADR-015 · Incremental local scheduling

- **Context** — Admission needs cycle rejection, bounded concurrency and durable mandatory joins on a small local machine.
- **Selected approach** — Validate with Kahn's algorithm. Persist incoming counts and indexed edges. Use one priority heap per workflow and an application-wide semaphore. A supervised coroutine fills available slots after commit.
- **Alternatives considered** — Scan the full graph after each completion, create every coroutine in advance or delegate execution to an external scheduler.
- **Advantages** — Pending work consumes no invocation slot. Each successful parent releases its own edges. Readiness, claims and winner decisions can be tested separately.
- **Disadvantages** — Per-workflow locking serializes short writes. The heap and signals do not survive process exit. There is no global priority ordering.
- **Trade-off** — Bound the number of local runs, slots, messages and generated nodes. Preserve the execution contracts needed for authenticated remote claims later.
- **Revisit when** — Phase 4 introduces workers or measured queue delay justifies a different fairness policy.

## ADR-016 · Commit authority and planner expansion

- **Context** — Concurrent completions can race with cancellation, shared context and changes to a join.
- **Selected approach** — Use one run per workflow and one logical result per task. Bind the result to a current attempt, validate the observed inputs under lock and commit the scoped patch, receipts, graph expansion and readiness changes together. Permit a single bounded review template.
- **Alternatives considered** — Let agents write the graph, merge stale patches blindly or hold the workflow lock throughout execution.
- **Advantages** — The outcome is attributable. A failed proposal rolls back without releasing descendants. Late output cannot displace a terminal winner.
- **Disadvantages** — A long transaction or large context would increase contention. Template growth and message budgets restrict executable graph size.
- **Trade-off** — Keep structural limits from Phase 0 and the stricter local Phase 2 message ceiling. One local attempt is allowed. There is no automatic crash replay.
- **Revisit when** — Distributed retry, recovery, larger sources or model turns require additional admission budgets and reconciliation.

## ADR-017 · A single control plane and authenticated pull workers

Accepted for Phase 4. Extends ADR-015 and ADR-016. The Phase 3 heap and process-local semaphore cannot authorize independent worker processes. PostgreSQL already owns context revisions, task state and winning attempts.

- **Decision** — Keep one loopback API, with separate asynchronous scheduling and relay loops. Use PostgreSQL row locks and a transaction-level advisory lock for distributed capacity and lease decisions. Let workers pull references through one Redis Streams group and request work and settlement over authenticated HTTP.
- **Alternatives** — Direct worker database writes would spread write credentials and policy. Pub/Sub can lose offline notifications. A list would need separate tracking of readers, abandoned entries and acknowledgement.
- **Consistency** — Persist READY and dispatch intent together. Publish after commit and reconcile by generation. Stage computation outside the database and materialize agent protocol receipts only inside fenced acceptance. A lost attempt retains diagnostic lifecycle events without granting it an authoritative context entry.
- **Cost** — Extra HTTP traffic and serialized control transactions bound throughput. The relay scans a bounded set of ready tasks. A single local bearer bootstrap and loopback transport require a trusted host. No global priority or exactly-once external effect is promised.
- **Revisit** — Reconsider the lock, session distribution, worker isolation and scheduling topology before allowing multiple control planes or mutually untrusted hosts. Generalized retry and checkpoint policy remain deferred.

## ADR-018 · Control-plane inference and transactional cache

Accepted for Phase 5. Independent workers share one small local model host. The API owns a startup catalog of pinned revisions and one asynchronous generation slot. Workers identify the attempt and generation. The API reconstructs the prompt and applies the [routing and accounting policy](INFERENCE.md).

- **Consistency** — Reserve under the workflow lock, release it during generation and recheck authority before settlement. PostgreSQL can commit the usage record and owner-scoped cache entry together. Keeping this cache in Redis would need a separate protocol to prevent publication after revocation.
- **Cost** — One slot limits throughput. Conservative charges can exhaust a budget when the provider omits usage. Catalog changes require restarting the API. The design assumes trusted local services and one control plane.
- **Revisit** — Measure queue delay and memory before increasing parallelism. Native batching needs per-request output, cancellation and usage semantics. Multiple controllers would also need coordinated admission and model health state.

## ADR-019 · One authorized workflow stream

Accepted for Phase 7. The monitor follows one workflow at a time. This narrows [ADR-008](#adr-008--live-updates) to a read-only WebSocket carrying pages from the same ordered history as the [events endpoint](API.md). Operator views refresh separately over REST. Filter the timeline in the browser so gaps remain detectable.

Each connection reads up to 100 committed events per page and releases the transaction before sending. When caught up, it checks again after 550 ms. A three-second send deadline and connection limits bound slow readers. Rechecking the session and owner on every page lets logout revoke an existing connection. Polling PostgreSQL adds reads per active viewer. Measure concurrent viewer load before introducing a wake-up mechanism.

## ADR-020 · Single-host demo release

Accepted for release preparation. The API admits runs and enforces process-local concurrency. The worker client requires a loopback API, the Redis client accepts local transports and the real model is pinned to an Ollama digest. A single Linux host preserves those boundaries. Use systemd for process isolation and restarts, nginx for TLS and WebSocket upgrades, and local sockets for storage. The [runbook](../infra/README.md) describes the service users, backup procedure and access restrictions.

- **Alternatives** — Splitting a static frontend and free app services would still require somewhere to run persistent workers and private inference. A container stack would need additional networking configuration for the existing loopback constraints.
- **Trade-off** — One host simplifies operation but can fail as a unit. A local dump cannot protect against host loss. Require independent backups and measure CPU inference latency before inviting reviewers.
- **Revisit** — Reconsider separate hosts when capacity or uptime requires them, after designing authenticated service transport and coordinated admission.
