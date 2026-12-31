# System architecture

## Phase 4 execution boundary

The API selects one backend at startup. The default uses the local supervisor below. Distributed mode uses one scheduler loop, an independent asynchronous relay and separate worker processes. The shared Execution service still validates the DAG, applies per-workflow limits, pins assignments, maintains incoming counts and commits accepted outputs. The backend binding persists on admission.

```text
Owner ── session + CSRF ──> FastAPI ─── transactional decisions ──> PostgreSQL
                               ▲                                    │
                       private HTTP                           READY + outbox
                               │                                    │
                        Worker processes <── Redis Streams <── API relay
```

Workers read one reference per free slot. Only the control plane supplies the scoped input and commits the typed response. The relay can be offline while the scheduler enforces cancellation and expiry. A broker restart can require another publication. Read the [delivery, capacity and fencing design](DISTRIBUTED_EXECUTION.md) and [ADR-017](DECISIONS.md). Later diagrams describe target components, including inference and visualization, beyond this implementation.

## Phase 3 local execution

One FastAPI process owns a lifespan-managed `Supervisor`. A run is the same owned workflow row created by the draft API. Nine application tables now cover the catalog, workflow, message exchange, graph, attempts and events. The [demo](DEMO_WORKFLOW.md) uses the same admission and execution services as the API.

1. **Validate.** `Graph` rejects duplicate keys, invalid endpoints, repeated edges and self-links. `topology` builds parent and child lists, copies the incoming counts and repeatedly removes a zero-count node using a deque. Each outgoing edge reduces one count. A nonempty remainder proves a cycle. Kahn's algorithm takes `O(V + E)` time and space, excluding schemas, database queries and selection. Disconnected components are legal.
2. **Admit.** Lock the owned draft, verify the ETag and command identity, validate capabilities and pin the approved source, agent revisions, typed inputs, limits and output contracts. A transaction-scoped PostgreSQL advisory lock serializes the four-run capacity check across admissions. Commit QUEUED and immutable task specifications before launching the coordinator. A failed request never starts a background job.
3. **Claim.** Only roots initially become READY. The heap orders by descending integer priority, ascending ready time and ascending persisted task UUID. A generation is queued once. Choose and reserve capacity before creating an invocation task. A guarded database update checks workflow, task ID, generation, remaining count and READY state. Only the winner creates an attempt. Ties are reproducible for fixed persisted IDs. Different runs receive fresh UUIDs.
4. **Invoke.** Resolve the pinned member against current availability. Deliver the assignment through [the local bus](AGENT_PROTOCOL.md), collect the exact authorized input keys and release the database connection. Each handler gets a private read view and restricted tools. No session is shared across concurrent coroutines. The workload overlaps asynchronous waits. It provides no multicore speedup guarantee for Python CPU work.
5. **Settle.** Under the workflow lock, verify the live generation, attempt, immutable spec and database deadlines. Commit typed output, receipt chain, context, winning attempt, state counts and events together. Each newly successful task touches its pending children using the dependency index. A mandatory join enters the heap only on a decrement to zero. A failed parent skips descendants transitively. See the [state machine](WORKFLOW_LIFECYCLE.md) for terminal precedence.
6. **Expand.** Only a pinned root planner can return the approved topic template once. Reserve deterministic identities at admission so consumers have fixed input keys. At settlement recheck authority, grants, live budget, distinct keys, limits, endpoints and cycles on the combined graph. Insert new tasks, outgoing edges and prerequisites for pending verifier joins before releasing the planner's children. The original graph remains unchanged. Failed validation rolls back the entire publication.

### Costs and limits

A heap push or pop is `O(log V)`. Per-run heap storage is `O(V)`. Across static execution the pure bookkeeping costs `O(E + V log V)` with indexed adjacency traversal. A planner expansion revalidates in `O(V + E)`. Actual wall time includes SQL round trips, row locks, role checks and commit latency. The current bus revalidates bounded receipt history on each delivery, up to quadratic total work in the message count. Context rewrites are capped at 128 KiB. See [measurements](BENCHMARKS.md).

Four active runs and four process slots are upper bounds. Workflow concurrency defaults to two. One coordinator fills only available slots, with no coroutine per pending vertex. Priority applies within a workflow to work known ready at each dispatch. There is no preemption or global priority ordering. A low priority task can wait behind higher priority arrivals. Finite expansion, a fixed deadline and no automatic retries bound that wait. The semaphore limits capacity without promising fairness across workflows.

## Phase 2 collaboration retained for compatibility

FastAPI handles accounts, signed sessions, owner-scoped drafts, agent configuration, discovery and read-only collaboration history. Six application tables preserve the registry, original drafts, receipts and events. The collaboration host runs in-process on a pinned test-mode draft, with no change to workflow lifecycle state.

1. A trusted host provisions allowed revisions and binds a snapshot digest, planner, membership and budgets to the draft. A registry definition stores data. A short-lived typed `Agent` object supplies reviewed behavior for each role. No Python entry point comes from a user.
2. The planner selects a prefix of the analysis, verification and reporting template from the requested goal. `Delegator` resolves recipients by capability. A successful plan is the causal parent of each proposal. Only the planner can delegate.
3. `Transport.submit` takes the actor separately from the envelope. `LocalBus` validates routing, budgets, receipts and context. The host delivers the accepted task through `Agent.receive` with an assigned read interface and validates the returned output. A future worker adapter can use the same input and output types after authenticating its assignments.
4. The analyst and verifier independently read the two approved files. The synthesizer joins the exact finding IDs to the review. The host checks the proposed report against the permitted context entries. The [demo](DEMO_WORKFLOW.md) fixes the order of these calls. It never traverses draft edges.
5. The owner can page message metadata or read typed context. Logs include selection outcome, workflow, agent, correlation, message when assigned, depth, context revision, duration and bounded failure reason. A log describes an operation inside a transaction. The database is authoritative for commit status.

Nanda Town inspired the idea of specialized participants finding one another by capability. InferenceGrid defines its own protocol, selection algorithm and coordination code. No Nanda Town integration, interoperability or orchestration framework is involved.

### How discovery selects an agent

The registry queries the owner's current, enabled revisions, restricts selection to pinned members for delegation and applies an indexed existence test per required capability. It streams batches of 64. The ranker rejects unavailable definitions, differing scope, missing mandatory capabilities and missing tool grants. Among eligible definitions it maximizes optional matches, then integer priority, then chooses the lowest UUID. The result identifies the required and matched optional capabilities, grants requested, scope, priority and version. Before delivery both participants are rechecked under shared locks. A miss ends the request.

For `n` returned candidates, up to `c` capabilities per candidate and `q` requested skills and tools, the application pass takes expected `O(n × (c + q))` time using sets. It retains the best match and a bounded batch of definitions. SQL cost depends on index selectivity and the query plan. UUID order is reproducible for a given catalog but can favor a single winner indefinitely. SQL aggregation with a top-one query could reduce data transfer at higher volume. Fair rotation would need shared state and different reproducibility guarantees. Availability is configured, with no live worker health signal.

## Target execution architecture

The following diagrams describe later phases. Eventually one workflow represents one execution. Rerunning a definition creates a new workflow ID. The first target is a single Mac running independent processes.

## System boundary

```mermaid
flowchart TB
    U[Owner or operator] -->|HTTPS and WebSocket| G
    subgraph App[FastAPI process]
        G[API gateway] --> A[Agent engine]
        G --> S[DAG scheduler]
        A <-->|Proposals and decisions| S
        S --> R[Outbox relay and reconciler]
    end
    G --> P[(PostgreSQL)]
    A --> P
    S --> P
    R --> P
    R --> Q[(Redis Streams)]
    Q --> W[Worker processes]
    W -->|Internal control API| G
    W --> I[Inference module in worker]
    I --> L[Ollama on loopback]
    I -. Optional .-> C[Approved cloud adapter]
    I -->|Budget and usage via control API| G
    G --> O[Logs, metrics and trace spans]
    W --> O
    S --> O
```

## Responsibility and authority

| Component | Owns | Boundary |
| --- | --- | --- |
| API gateway | Authentication, owner and operator checks, body limits, schema validation, REST commands, query views and WebSocket subscriptions | No graph policy in handlers. Internal worker requests use a separate principal and listener. |
| Multi-agent engine | Versioned registry, capability intersection, deterministic selection, delegation, typed messages, context revisions and evidence-bearing results | Proposes changes to the scheduler. Stops on terminal result, exhausted limits, repeated proposals, denial or cancellation. |
| Workflow orchestrator | DAG construction and validation, cycle detection, prerequisites, priority, bounded parallelism, expansion, retry timers and terminal reduction | Own implementation in Python. All execution paths share the [transition rules](WORKFLOW_LIFECYCLE.md). |
| Distributed execution | Outbox relay, Redis Streams, consumer groups, heartbeats, slot admission, lease fencing, reclamation and graceful drain | The queue carries references. Only a committed claim authorizes work. |
| Intelligent inference | Registry metadata, health, adapters, capability routing, token reservations, cache eligibility, optional batch compatibility and per-call records | Policy starts local and deterministic. Cost and latency optimization follow measurement. See [inference](INFERENCE.md). |
| Persistence | PostgreSQL workflows, task versions, attempts, context, messages, checkpoints, outbox, execution events, inference records and recovery timers | Redis holds transport and expendable data such as cache entries and rate counters. Losing Redis must not erase business state. |
| Observability | Structured logs, correlation and trace propagation, counters, histograms, event replay and worker health | Socket delivery can lag. Query the durable event log for gaps. |

The API process starts one scheduler loop and one relay with bounded work per tick. Supervise their health separately from HTTP readiness. A second process may contend safely through database guards, but leader election and service extraction are deferred. Workers run the same versioned package with restricted access to the control API and their queue. They receive scoped inputs and have no direct database credentials.

## Workflow execution

```mermaid
sequenceDiagram
    actor Owner
    participant API
    participant Scheduler
    participant DB as PostgreSQL
    participant Relay
    participant Stream as Redis
    participant Worker
    Owner->>API: Create and validate graph
    API->>DB: Save owner and CREATED definition
    Owner->>API: Start with idempotency key
    API->>DB: Revalidate revision and commit QUEUED
    API-->>Owner: 202 with workflow ID
    Scheduler->>DB: Lock run and enter RUNNING
    Scheduler->>DB: Commit READY roots, events and outbox
    Relay->>Stream: Publish committed dispatch keys
    Stream-->>Worker: Deliver entry to available consumer
    Worker->>API: Claim task generation
    API->>DB: Reserve slot and create leased attempt
    Worker->>API: Submit fenced result with evidence
    API->>DB: Commit outcome, release slot and record event
    API-->>Worker: Durable decision
    Worker->>Stream: Acknowledge entry
    Scheduler->>DB: Release eligible children or finalize run
    API-->>Owner: Stream committed events and serve result
```

### Scheduling algorithm

1. Resolve graph keys within the owner, reject missing or duplicate nodes and edges, self-links, invalid inputs, unapproved capabilities and over-budget plans. Run Kahn's algorithm on a copy. If fewer than all nodes are removed, reject the cycle before execution. Validation costs O(V + E) excluding schema checks.
2. Recompute readiness from durable parent outcomes at each affected join. A guarded write creates one READY generation and one dispatch intent. Local P3 execution uses the same claim rules with an in-process runner. P4 enables the relay and distributed runner instead.
3. Among eligible tasks order by descending integer priority, ascending ready time, then task ID. Cap admitted work per workflow and globally. Priority governs admission to dispatch. Stream order, retries and independent workers can change actual start order. Finite plans bound the initial starvation risk. Measure waiting by priority before adding aging.
4. Process an authorized expansion with the planner result in one transaction before releasing children. Permit only approved templates, new nodes, edges into new nodes or still-PENDING joins and references within the same run. Revalidate the complete graph and counters under the workflow lock. Never change a READY or running node's prerequisites. Reject the whole patch on conflict.
5. On every outcome evaluate deadlines, skips, retry eligibility and terminal reduction. Poll incomplete runs as a backstop if a notification disappears. Do not finalize while accepted expansion work is outstanding.

## Planned worker-mediated agent communication

```mermaid
sequenceDiagram
    participant Planner
    participant Engine
    participant DB
    participant Scheduler
    participant Specialist
    Planner->>Engine: capability.discover
    Engine->>DB: Filter allowed capability versions
    Engine-->>Planner: Authorized candidates
    Planner->>Engine: task.delegate with causal parent
    Engine->>Scheduler: Check graph, grants and remaining budget
    Scheduler->>DB: Store message and admitted graph changes
    Scheduler-->>Specialist: Deliver scoped task after claim
    Specialist->>Engine: task.accept
    Specialist->>Engine: agent.result with context revision
    Engine->>DB: Validate lease, persist result and scoped patch
    Engine-->>Planner: Correlated committed outcome
```

Logical agents exchange [protocol messages](AGENT_PROTOCOL.md) through the engine. The worker control API mediates worker-side calls. Agents do not open peer sockets. A planner may finish after submitting its plan. A reply is a durable message and does not require a waiting process or a recursive model call.

## Dispatch and pressure control

```mermaid
flowchart LR
    A[READY and outbox committed] --> B{Dispatch headroom?}
    B -->|No| C[Keep durable backlog]
    C --> B
    B -->|Yes| D[XADD to pool stream]
    D --> E[Free slot reads with XREADGROUP]
    E --> F{Database claim}
    F -->|Current generation| G[Lease attempt and execute]
    F -->|Stale or duplicate| H[Confirm durable disposition]
    F -->|Service unavailable| I[Leave pending]
    G --> J[Commit guarded outcome]
    J --> K[XACK]
    H --> K
```

Start with one homogeneous stream and one execution group. A unique consumer per process incarnation reads at most its available slots. Registration verifies worker credentials, queue membership and a configured capacity ceiling. A heartbeat every 5 s updates liveness and renews only listed valid attempts. Treat 15 s of silence as suspect and use the independent 30 s lease for takeover. A fresh heartbeat cannot resurrect an expired attempt.

Use proposed starting bounds of 32 tasks per workflow, four active workflows and at most twice the healthy pool's slots in outstanding published or reserved dispatches. Serialize relay admission per pool, reconcile outstanding keys against PostgreSQL and throttle duplicates. Pause publishing with no capacity. Bound stream retention by trimming acknowledged history behind the oldest pending and unread positions. Reject new starts at the active-run limit with a retry hint. Draining workers stop reading, keep renewing current leases during a bounded grace period and relinquish unfinished work through the same recovery path.

## Proposed extended inference request routing

The [implemented engine](INFERENCE.md) centralizes Ollama access and cache settlement in the control plane. The diagram below describes a broader future interface.

```mermaid
flowchart TD
    R[Validated request] --> F[Filter by mode, policy, health and capabilities]
    F --> M{Candidate fits?}
    M -->|No| E[Record rejection]
    M -->|Yes| C{Eligible cache hit?}
    C -->|Yes| H[Record reuse and source]
    C -->|No| B{Reserve tokens and slot}
    B -->|Denied| E
    B -->|Granted| P[Call selected adapter]
    P --> S{Valid response?}
    S -->|Yes| T[Record usage and validate output]
    S -->|No| X[Account for failure]
    X --> D{Fallback allowed and unused?}
    D -->|Yes| F
    D -->|No| E
    H --> V[Return labeled result]
    T --> V
```

## Worker failure and recovery

```mermaid
sequenceDiagram
    participant W as Worker A
    participant DB as Control API and PostgreSQL
    participant Q as Redis
    participant R as Reconciler
    participant B as Worker B
    W->>DB: Claim generation 1
    Note over W: Process stops before result
    R->>Q: Inspect or reclaim idle deliveries
    R->>DB: Check database lease and workflow state
    alt Lease expired and retry allowed
        R->>DB: Mark LOST and set RETRY_WAIT
        R->>Q: Acknowledge obsolete delivery after commit
        R->>DB: At due time create READY generation 2 and outbox
        DB-->>Q: Relay publishes generation 2
        Q-->>B: Deliver retry
        B->>DB: Claim new attempt and commit
        B->>Q: Acknowledge
        W-->>DB: Late result from old attempt
        DB-->>W: Reject stale fence
    else Lease still valid
        R->>DB: Keep existing attempt authoritative
    end
```

A database sweep handles expired leases even if no stream entries survive. A Redis pending claim changes delivery ownership only. See [dispatch consistency](DATABASE.md) for lost publication and duplicate cases.

## Data flow and observability

```mermaid
flowchart LR
    S[Pinned untrusted snapshot] --> T[Read-only bounded tools]
    T --> A[Agent working set]
    A -->|Scoped excerpts| I[Inference adapter]
    I -->|Untrusted structured output| A
    A --> V[Schema and evidence checks]
    V -->|Fenced write| D[(PostgreSQL)]
    D -->|Task references via relay| Q[(Redis)]
    Q -->|Dispatch keys| W[Worker]
    W -->|Mediated reads| A
    D -->|Verified report| U[Owner]
    D -->|Ordered events| G[Authorized sockets and REST]
    W -->|Redacted timings| O[Telemetry]
    G -->|Delivery counters| O
```

Propagate trace context across the request, outbox, worker and inference adapter. Emit JSON logs with timestamp, severity, component, correlation ID, workflow/task/attempt IDs where applicable, trace/span IDs, outcome, duration and error code. Keep prompts, source, secrets and personal identifiers out. Use low-cardinality labels for active and stale workers, slots, oldest READY age, pending deliveries, publication lag, retries, model latency and tokens, cache disposition, run duration and outcomes. Start with local counters and spans. Add an OpenTelemetry exporter only when needed. The [measurement plan](BENCHMARKS.md) separates fixture and real model series.

## Resource envelope

Run one API process, one worker with one slot, a small PostgreSQL pool and Redis on loopback. The UI, telemetry collector, Docker VM and model server are optional for core tests. Prefer native services on 8 GB. Bound file reads, queues and context. Allow two slots only for explicit concurrency tests. For a real run, load one small quantized model, limit its context and measure memory pressure and swap before increasing concurrency. Do not assume any specific model fits until tested. No GPU, cloud account or always-on cluster is required.
