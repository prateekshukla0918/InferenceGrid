# Distributed execution

One loopback FastAPI process runs a scheduler and an independent asynchronous outbox relay. Each worker is a separate OS process. PostgreSQL owns identities, attempts, deadlines, the accepted graph and the context. Redis 7+ transports references. See [setup](../README.md), [operational endpoints](API.md) and [failure demos](DEMO_WORKFLOW.md).

## Path of one task

1. Owner admission pins the graph, agent revisions, inputs, budgets, deadline and execution pool. A null pool selects the local supervisor. A different backend cannot start, cancel or claim that admitted run. The original scheduler still releases only children whose remaining count reached zero.
2. The transaction that changes a distributed node to READY increments its generation and inserts one unique outbox row. There is no Redis call in this transaction. A rollback removes both changes. On each sweep the scheduler starts queued runs, processes cancellations and checks deadlines, even without a fleet.
3. The relay looks for live, dependency-free work. It orders by descending priority, ready time and task UUID. It reserves with row locks, a unique token and five-second expiry. It releases locks before contacting Redis, then records the returned stream ID only for that token. A late confirmation cannot replace a newer reservation. Publication timestamps record database confirmation, which can follow a fast claim.
4. A free worker slot asks for one item. The API authenticates the worker and checks the full envelope against the outbox, workflow and pinned spec. A guarded READY → RUNNING update creates a leased attempt and closes the outbox. The worker gets only its authorized task, agent definition and immutable input namespaces via HTTP. For model-assisted analysis the API invokes the [approved provider](INFERENCE.md) under the same attempt fence.
5. The control plane reloads the pinned task, locks the workflow, checks the session, worker, attempt, generation and database time, and rechecks agent eligibility. It materializes the protocol receipt chain, validates output, applies the scoped patch, expands any approved plan and releases child counters together. A final lease check after flushing can roll back the entire transaction. Stale or rejected data cannot become shared context. The committed attempt and task winner identify the accepted result.
6. The API commits before replying. The worker acknowledges the exact stream ID only after a durable disposition. A lost HTTP reply leaves the entry for inspection. See [lifecycle](WORKFLOW_LIFECYCLE.md) for cancellation and deadline precedence.

## Delivery semantics

Pub/Sub sends transient notifications to currently connected subscribers. A list supports blocking pops but needs additional bookkeeping to track unfinished work. A stream retains numbered entries. The `agents-v1` consumer group distributes new entries with `XREADGROUP`. Its pending entries list tracks delivered, unacknowledged IDs, visible through `XPENDING`. `XAUTOCLAIM` moves idle entries to a consumer for inspection. Redis ownership alone confers no execution authority.

Key `ig:{environment}:{pool_name}:dispatch` holds one field, `dispatch`, with a maximum accepted size of 2 KiB. Protocol 1.0 requires a dispatch UUID, workflow and task UUIDs, positive generation, correlation UUID, UTC creation and workflow deadline and distinct required capabilities. Payloads, agent output, cookies and credentials stay out of Redis. Unknown fields, invalid JSON and invalid contracts produce an identifier-only log and disposal. Malformed stream entries cannot create task failures. Dead letters require an authoritative task and attempt. A valid reference can be reoffered from PostgreSQL.

At-least-once delivery permits repeats. The single group uses `XACK` and `XDEL` in a Redis transaction for just the resolved ID. An obsolete generation or a separate duplicate ID can be discarded. Reclaiming the live original ID defers acknowledgement. A new offer after lease loss has a new dispatch ID and generation, so an old ACK cannot remove it. External tool effects cannot be made exactly once by this transaction.

| Interruption | Recovery |
| --- | --- |
| Database commits before XADD | The open outbox remains eligible. After broker errors record a safe code, wait 0.5 s for each of the first two retries, then probe once per reconciliation interval until the workflow deadline. |
| XADD succeeds before confirmation | The relay reservation expires. An unclaimed task can be published again under its original logical ID. |
| Confirmed message disappears | After `IG_RECONCILE_SECONDS` (10 s), reoffer still-READY generations when capacity permits. A lost group is recreated from `0-0`. No restoration of arbitrary Redis data is promised. |
| Reader exits before claiming | Another worker inspects the idle entry or takes a reconciled offer. |
| Worker disappears during execution | The workflow stays fenced until lease expiry. Record LOST and issue at most one replacement by default. |
| Commit succeeds but ACK is lost | A later reader proves closure and acknowledges without repeating result publication or decrementing joins. |

## Capacity, time and availability

The shared admission ceiling is four active workflows per database. Within a pool the defaults are one slot per worker (1–4), four active attempts globally, 16 undelivered entries and eight total outstanding stream IDs. The total cap conservatively bounds potential pending entries, so the smaller limit can bind first. The relay counts reservations and existing offers against workflow and live worker slots. Claim decisions serialize with a PostgreSQL advisory transaction lock, then check running attempts and workflow counters. Queue snapshots assume a single producer. A newly ready high-priority task cannot preempt an existing offer. Streams provide no strict global execution order.

A 200 ms scheduler sweep supplements wakeups. Without workers the workflow may be RUNNING with READY nodes in PostgreSQL. It still expires at its deadline. Queue wait runs from READY to claim. Active time covers an authorized attempt including input transfer and settlement. Worker slot utilization is occupied slot-seconds divided by available slot-seconds. Pending entries can include lost readers and committed work awaiting ACK. Backpressure postpones publication or claim instead of starting unbounded jobs.

PostgreSQL supplies the clock. Defaults are one-second heartbeats, stale after three seconds and six-second leases, always capped by the task deadline. Only the assigned live incarnation can extend a listed active generation. A heartbeat cannot revive an expired lease or stale worker. SIGTERM and SIGINT stop new consumption, keep renewing active work while draining, then mark the worker OFFLINE. A missing authorization cancels cooperative work. Blocking tools may continue externally. A dead process is marked STALE independently of its leases. `IG_REASSIGNMENTS` allows 0–2 replacements, default 1. A hard timeout or arbitrary agent failure gets no automatic retry.

## Operations and limits

The native helper manages only checkout-private development and test directories. Each Redis has TCP disabled, a user-only socket, 64 MiB maxmemory, noeviction, AOF with every-second fsync and no scheduled snapshots. A crash can lose recent writes. Under memory pressure publication can fail while PostgreSQL retains open work. Check disk and Redis health before resuming. Use `sh scripts/redis.sh status` or `IG_ENV=test sh scripts/redis.sh status`. Stop workers, then the API, then use `sh scripts/redis.sh stop` and its test equivalent. Restart via `start`. Avoid deleting keys or resetting services shared with other applications.

An existing private Redis can be selected using `IG_REDIS_URL` with a Unix socket or an authenticated loopback URL and configured port, for example `redis://127.0.0.1:6380/0` with credentials injected privately when needed. Configure the identical pool, bootstrap secret, lease and heartbeat settings on all processes. Set `IG_WORKER_API` to the loopback API origin if its port changes. Redis and PostgreSQL remain separate dependencies. API readiness checks schema and Redis connectivity in distributed mode. Fleet readiness requires inspecting operator capacity separately.

The deployment supports one trusted control plane, one group per pool and homogeneous same-host workers. See [security](SECURITY.md) and the [restart procedure](WORKFLOW_LIFECYCLE.md). A replacement API can resume durable state. Multi-host failover and arbitrary external effects remain outside the execution guarantee.
