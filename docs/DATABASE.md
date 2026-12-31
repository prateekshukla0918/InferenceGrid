# PostgreSQL data model

## Implemented in revision 0001

PostgreSQL 17 owns durable state. The initial Alembic migration created three application tables. Revisions `0002` and `0003` extend them as described below. The API never creates tables on startup. See the [setup guide](../README.md) for migrations. The broader ER diagram and detailed catalog below describe the target design.

| Table | Phase 1 columns and integrity |
| --- | --- |
| `users` | UUID PK, unique lowercase `email_normalized`, `password_hash`, checked `role`, nonnegative `session_epoch`, nullable `disabled_at` and `created_at`. The signed cookie references this account. There is no session token table. |
| `workflows` | UUID PK, FK `owner_id`, name, state constrained to CREATED, JSONB graph in `definition` and JSONB `limits`, checked provider mode and failure policy, positive revision and event sequence, immutable creation key and digest, creation timestamp. Unique owner/key and B-tree on owner, creation time and UUID for backward history scans. |
| `execution_events` | Composite PK `(workflow_id,seq)`, positive sequence, workflow FK with cascade on draft deletion, kind, request correlation UUID and creation timestamp. Initially recorded draft creation and update metadata. |

Every request gets a short-lived async session with commit or rollback before response delivery. Insert-on-conflict serializes owner-scoped creation keys. A locked owner lookup and revision check prevent lost edits. Draft changes and their events commit together. Physical deletion is limited to CREATED drafts. Automated retention, task tables, checkpoints, Redis and outbox delivery are future work.

## Implemented in revisions 0002 and 0003

An upgrade from `0001` keeps users, session epochs and workflow IDs. Run `uv run --locked alembic upgrade head` for development and repeat with `IG_ENV=test` for the test database. Check both with `alembic check`. Six application tables were present at `0003`.

| Storage | Integrity and access path |
| --- | --- |
| `agent_definitions` in `0002` | UUID per revision, owner FK, unique owner/name/version and one current row per owner/name via partial unique index. Role, positive revision and JSON container checks. An owner/creation/ID index supports paging. A locked update retires one revision and inserts its replacement atomically. |
| `agent_capabilities` in `0002` | FK to definition with cascade. Composite PK on agent, skill and version. v1 capability names are checked and `ix_capability_lookup` covers skill, version and agent. Application policy also checks role, scope and grants. |
| `agent_messages` in `0003` | UUID primary key, composite owner FKs to workflow and both endpoints, causal FK within workflow, unique workflow/sequence and workflow/interaction/type. PostgreSQL checks v1, positive sequence and deadline ordering. A workflow/correlation/sequence index supports tracing. Store the typed JSONB payload, digest and separate creation and receipt timestamps. |
| `workflows` additions | Trusted nullable `collaboration` holds the pinned grant. `context` defaults to an empty JSONB object with a 128 KiB check. `context_revision` starts at zero, independent of the draft ETag. Each key names an interaction and holds one attributed, timestamped, immutable output. |
| `execution_events` additions | JSONB `data` defaults to an empty object. A receipt and its metadata event share the workflow sequence. Creation and editing still consume sequence numbers, so message history may have gaps. |

The delegation receipt is the assignment record. Evidence belongs to the typed result and context. There are no task or attempt rows. The [protocol](AGENT_PROTOCOL.md) explains replays and write conflicts. A workflow row lock serializes validation and the revision increment. A transaction savepoint rolls back a rejected delivery, including its receipt. Caller commit controls durability.

Deleting a draft cascades its messages and events and removes the context. Account and agent revisions persist. There is no automated expiry of stored records. Treat payloads and the database as private. A downgrade removes Phase 2 data. Tests exercise rollback in an isolated schema, including an upgrade of populated `0001` tables.

## Implemented in revision 0004

`0004_local_dag_execution` upgrades existing `0003` databases in place. It replaces the draft-only state check and adds workflow start key and digest, correlation, queue/start/deadline/cancel/finish times, outcome, generated count and a task-state count map. A state/deadline index supports inspection of unfinished runs. The authored graph, limits and policy are frozen by the CREATED mutation guard. The existing draft and interaction records remain readable.

| New table | Local guarantees |
| --- | --- |
| `workflow_tasks` | UUID per logical node, unique workflow/key, owner-bound workflow and agent FKs. An immutable JSONB spec stores the typed input, required skills, tool scope, timeout, role, priority and depth. Mutable state includes remaining dependency count, revision, ready generation, timestamps, error, result digest and winner. A state index supports closure and inspection. |
| `task_dependencies` | Composite workflow/parent/child PK, no self-edge and both endpoints bound to that workflow. The primary index supports child release and the reverse index supports prerequisite inspection. |
| `execution_attempts` | Attempt UUID, logical task FK, ordinal, generation, deadline, start, finish, revision, disposition and safe error. Unique per task/ordinal and task/generation. Partial unique indexes enforce at most one live and one successful attempt. The deferred composite winner FK points back to the same task. |

All transitions lock the workflow first. A conditional READY update and generation check fence claims. The attempt, winner, scoped patch, event sequence and affected dependency counts commit together. A rejected transaction publishes no new output. Timings use UTC. Event sequence defines the authoritative order. Only unused drafts can be deleted. Retain run records and results with the workflow pending future retention policy.

Use `alembic upgrade head` through the locked environment. Downgrading revision `0004` restores the CREATED-only guard, so it refuses an executed database. Use rollback-only scratch schemas to test that path. The populated migration test verifies users, agent revisions, capabilities, workflows, context revision and message identity across the round trip.

## Implemented in revision 0005

The migration preserves local rows with nullable distributed fields. The isolated migration test carries a winning attempt, task result and prior context revision through a populated upgrade, downgrade and re-upgrade. Downgrade refuses distributed history.

- `workflows.dispatch_pool` binds admission to a pool. Null keeps the local path.
- `workers` stores name, unique process instance, pool, registration and heartbeat timestamps, session digest, capabilities, protocol, state and bounded capacity. A partial unique index protects live names per pool. Active workload is counted from running attempts.
- `dispatch_outbox` stores each unique task generation, workflow and task foreign key, priority, due time, relay token and expiry, publication attempts, timestamps, Redis ID, failures, duplicates and closure. The due index covers open rows. A READY task and this record share one transaction.
- `execution_attempts` gains worker and composite dispatch references, stream ID, input revision, renewal and expiry. A lease cannot exceed its hard deadline. Indexed live attempts drive capacity and expiry. The existing uniqueness guards still allow only one winner per logical task. A LOST attempt remains available for audit.

The [relay and claim design](DISTRIBUTED_EXECUTION.md) describes coordination. Existing sequenced events carry generation, lease acquisition, expiry, ready and settlement details. No published migration was changed.

## Implemented in revision 0006

Workflows gain `use_inference` and nonnegative used and reserved token counters whose sum cannot exceed the workflow allowance. Existing rows retain zero usage. `inference_calls` records one row per attempt and try number, with at most two tries. A partial unique index protects the single active generation slot. `inference_cache` stores owner-scoped validated suggestions and indexed expirations. A downgrade refuses to discard active or historical inference work. See [accounting and cache semantics](INFERENCE.md).

## Implemented in revision 0007

Readiness requires `0007`. Each admitted workflow stores `retry_policy`. The task constraint requires `retry_at` exactly in RETRY_WAIT. Attempt rows carry `failure_class` and `stop_reason`. Dead letters join failed tasks to this history. The unique message step now includes generation. Legacy and standalone collaboration receipts use generation zero. Retry attempts retain distinct assignment chains and share the same message allowance. A downgrade refuses to discard retry policy or classified failure history.

The [recovery procedure](WORKFLOW_LIFECYCLE.md) uses the committed graph, deadlines, context, counters and outbox directly.

## Proposed full schema

The eventual Redis transport may lose every entry without losing the accepted workflow, its budget or its results. The cost is reconciliation and possible duplicate delivery.

## Relationships

```mermaid
erDiagram
    users ||--o{ workflows : owns
    users ||--o{ agent_definitions : registers
    users ||--o{ model_definitions : configures
    agent_definitions ||--o{ agent_capabilities : advertises
    agent_definitions ||--o{ workflow_tasks : assigned
    workflows ||--o{ workflow_tasks : contains
    workflow_tasks ||--o{ task_dependencies : prerequisite
    workflow_tasks ||--o{ task_dependencies : dependent
    workflow_tasks ||--o{ execution_attempts : tries
    workers ||--o{ execution_attempts : runs
    workflows ||--o{ agent_messages : scopes
    workflow_tasks o|--o{ agent_messages : concerns
    agent_definitions ||--o{ agent_messages : sends
    agent_definitions ||--o{ agent_messages : receives
    agent_messages o|--o{ agent_messages : causes
    execution_attempts ||--o{ inference_requests : issues
    execution_attempts o|--o{ agent_messages : stages
    model_definitions o|--o{ inference_requests : serves
    workflows ||--o{ workflow_checkpoints : snapshots
    workflows ||--o{ execution_events : orders
    workflow_tasks o|--o{ execution_events : describes
    execution_attempts o|--o{ execution_events : records
    workflow_tasks ||--o{ dispatch_outbox : schedules
```

## Conventions and retention

`id` denotes a UUID primary key unless a composite PK is specified. All references below are foreign keys. `time` below means `timestamptz` in UTC, `int` means integer, `bigint` holds monotonic counters, `?` denotes nullable and `jsonb` stores a size-limited versioned object. Every record has a creation timestamp `created_at time`. Status fields are checked text using the [lifecycle](WORKFLOW_LIFECYCLE.md) or the stated enum. Unique constraints also supply indexes.

These are initial local retention defaults, subject to privacy review before hosting. **Run retention** means the lifetime of the active workflow plus 30 days from termination, or earlier authorized deletion after safe settlement. Expire abandoned CREATED drafts after 30 days. Purge related data as one dependency-aware operation, including cached material. Restrict deletion of referenced catalog versions and workers until history expires. Never retain raw credentials, repository archives or provider prompts in diagnostic rows.

## Catalog and ownership

### users

- **Purpose and keys** — Account, operator privilege and session revocation root. PK `id`. No foreign keys.
- **Columns** — `email_normalized text`, `password_hash text`, `role text` (owner or operator), `session_epoch bigint`, `disabled_at time?`.
- **Constraints and access** — Unique `email_normalized` for sign-in. Index `disabled_at` for cleanup. Registration always creates an owner.
- **Retention** — Account lifetime. Disable and revoke sessions immediately on closure, then erase identifiers and credentials when ownership records are safely purged.

### agent_definitions

- **Purpose and keys** — Immutable configuration revision. PK `id`, FK `owner_id → users`.
- **Columns** — `name text`, `version int`, `role text`, `enabled boolean`, `config jsonb`, `tool_grants jsonb`, `config_digest text`.
- **Constraints and access** — Unique `(owner_id,name,version)` and `(owner_id,id)`. Index `(owner_id,enabled,name)`. Updates create a new version, leaving existing task pins intact. Revocation can disable a pinned definition.
- **Retention** — Retain while enabled or referenced by a run or message, then purge retired revisions.

### agent_capabilities

- **Purpose and keys** — Indexed capability membership. PK `(agent_id,capability,version)`, FK `agent_id → agent_definitions`.
- **Columns** — `capability text`, `version int`, `constraints jsonb`.
- **Constraints and access** — PK excludes duplicates. Reverse index `(capability,version,agent_id)` supports intersection and owner filtering through the parent.
- **Retention** — Delete with the corresponding definition.

### model_definitions

- **Purpose and keys** — Operator-managed, shared model catalog. PK `id`, FK `registered_by → users`. Only an operator can add a version.
- **Columns** — `provider text`, `name text`, `revision text`, `adapter_ref text`, `capabilities jsonb`, `context_tokens int`, `max_output_tokens int`, `priority int`, `enabled boolean`, `health text`, `checked_at time?`, `policy jsonb`.
- **Constraints and access** — Unique `(provider,name,revision)`. Require positive token limits and an allowlisted adapter reference. Index `(enabled,provider,priority)`. Health is a staleable observation.
- **Retention** — Keep revisions through their last referenced inference record. Reassign catalog administration before deleting an operator.

## Graph and execution

### workflows

- **Purpose and keys** — Ownership, admission, policy, context and terminal outcome. PK `id`, FK `owner_id → users`.
- **Columns** — `name text`, `state text`, `revision bigint`, `definition jsonb`, `failure_policy text`, `provider_mode text`, `limits jsonb`, `generated_count int`, `tokens_reserved bigint`, `tokens_used bigint`, `context jsonb`, `context_revision bigint`, `event_seq bigint`, `result jsonb?`, `error_code text?`. Store `queued_at`, `started_at`, `deadline`, `cancel_requested_at` and `finished_at` as nullable times. Store `create_key`, `create_digest` and nullable `start_key`, `start_digest` as text.
- **Constraints and access** — Unique `(owner_id,create_key)`, `(owner_id,id)`. Start key scoped to the run. Require nonnegative counters within policy. Index `(owner_id,created_at DESC,id DESC)` for history and `(state,deadline)` for recovery.
- **Retention** — Run retention. Store snapshot identity and bounded derived artifacts, never arbitrary checkout contents.

### workflow_tasks

- **Purpose and keys** — Logical node and single accepted output. PK `id`, FKs `(owner_id,workflow_id) → workflows(owner_id,id)` and `(owner_id,agent_id) → agent_definitions(owner_id,id)`. Optional `(id,winner_id) → execution_attempts(task_id,id)` added after both tables exist.
- **Columns** — `node_key text`, `capability text`, `input jsonb`, `state text`, `priority int`, `generation int`, `depth int`, `iterations int`, `max_attempts int`, `ready_at time?`, `retry_at time?`, `result jsonb?`, `result_digest text?`, `error_code text?`, `revision bigint`.
- **Constraints and access** — Unique `(workflow_id,node_key)` and `(workflow_id,id)`. Only SUCCEEDED has a winner and result. Index `(workflow_id,state)`, partial READY index `(priority DESC,ready_at,id)` and partial RETRY_WAIT index `(retry_at)`.
- **Retention** — Run retention. Defer the winner foreign key during an atomic purge so attempts and their tasks can be removed together without temporarily clearing a successful task's winner.

### task_dependencies

- **Purpose and keys** — Directed prerequisite edges. PK `(workflow_id,parent_id,child_id)`. Both `(workflow_id,parent_id)` and `(workflow_id,child_id)` reference `workflow_tasks(workflow_id,id)`.
- **Columns** — Three UUIDs. Every edge requires a successful parent.
- **Constraints and access** — PK prevents duplicate edges and supports outward traversal. Check unequal endpoints. Reverse index `(workflow_id,child_id,parent_id)` for joins. Validate cycles under the workflow lock.
- **Retention** — Run retention, removed with the graph.

### workers

- **Purpose and keys** — Authenticated process incarnation, health and bounded capacity. PK `id`. No foreign keys. The service principal is provisioned outside this schema.
- **Columns** — `principal text`, `incarnation uuid`, `pool text`, `capacity int`, `busy int`, `state text` (online, suspect, draining, offline), `last_seen_at time`, `heartbeat_seq bigint`.
- **Constraints and access** — Unique `(principal,incarnation)`. Check `0 ≤ busy ≤ capacity`. Index `(pool,state,last_seen_at)`. Compare busy slots against live attempts during recovery.
- **Retention** — Keep offline metadata for at least seven days and through the last linked attempt.

### execution_attempts

- **Purpose and keys** — One physical try and its lease. PK `id`, FKs `task_id → workflow_tasks` and `worker_id → workers`. A P3 local runner uses a local worker identity.
- **Columns** — `ordinal int`, `generation int`, `state text`, `started_at time`, `lease_until time`, `deadline time`, `finished_at time?`, `error_code text?`, `outcome_digest text?`.
- **Constraints and access** — Unique `(task_id,id)`, `(task_id,ordinal)` and `(task_id,generation)`. Partial unique indexes on `task_id` for RUNNING and separately SUCCEEDED. Index live `(lease_until)` and `(worker_id,state)`.
- **Retention** — Run retention, including every failed or lost try.

## Communication and audit

### agent_messages

- **Purpose and keys** — Immutable [protocol](AGENT_PROTOCOL.md) receipt. PK `message_id uuid`. FKs `workflow_id → workflows`, optional `(workflow_id,task_id) → workflow_tasks`, `sender_agent_id` and `recipient_agent_id → agent_definitions`, optional `(workflow_id,causation_id) → agent_messages(workflow_id,message_id)`.
- **Columns** — `message_type text`, `protocol_version text`, `correlation_id uuid`, `payload jsonb`, `digest text`, `deadline time`, `received_at time` and optional `attempt_id uuid` referencing the sending execution attempt. Here `created_at` is the envelope timestamp. A staged message remains private to its attempt until a committed outcome event references it. Derive disposition from that event and attempt state.
- **Constraints and access** — Unique `(workflow_id,message_id)` and global PK. Validate both agents' ownership and causal chain in the same transaction. Index `(workflow_id,correlation_id,received_at)`.
- **Retention** — Run retention. Minimize payloads to structured values and scoped references.

### inference_requests

- **Purpose and keys** — One routing rejection, cache reuse or provider invocation per row. PK `id`, FK `attempt_id → execution_attempts`, optional `model_id → model_definitions` for pre-selection rejection. Group alternatives by `call_id uuid`.
- **Columns** — `try_no int`, `adapter_kind text`, `status text` (reserved, succeeded, failed, rejected or uncertain), `cache_status text`, `input_digest text`, `request_digest text`, `reserved_tokens int`, `charged_tokens int?`, `input_tokens int?`, `output_tokens int?`, `usage_source text`, `started_at time`, `deadline time`, `finished_at time?`, `error_code text?`, `cost_estimate numeric(16,6)?`. Preserve the original reservation and the amount actually charged separately for ambiguous timeouts.
- **Constraints and access** — Unique `(attempt_id,call_id,try_no)` prevents double reservation. Index `(model_id,started_at)` and open `(status,started_at)`. Derive owner through attempt → task → workflow.
- **Retention** — Run retention. Keep only sanitized aggregates thereafter.

### workflow_checkpoints

- **Purpose and keys** — Recovery summary at start, graph changes and terminal boundaries. PK `(workflow_id,revision)`, FK `workflow_id → workflows`.
- **Columns** — `revision bigint`, `event_seq bigint`, `context_revision bigint`, `graph_digest text`, `snapshot jsonb` with node generations, remaining counters and pending timers.
- **Constraints and access** — PK orders revisions for latest lookup. Unique `(workflow_id,event_seq)`. Capture a consistent committed revision with a corresponding event.
- **Retention** — During a run retain the latest two consistent snapshots. Keep the final one through run retention.

### execution_events

- **Purpose and keys** — Durable ordered workflow, agent and inference feed. PK `(workflow_id,seq)`, FK `workflow_id → workflows`, optional `(workflow_id,task_id) → workflow_tasks` and `(task_id,attempt_id) → execution_attempts`.
- **Columns** — `seq bigint`, `kind text`, `correlation_id uuid`, `trace_id text?`, `data jsonb` containing allowlisted state changes, durations and reason codes.
- **Constraints and access** — Increment `workflows.event_seq` under lock for each event. Require a task with any attempt ID. PK supports replay. Index `(workflow_id,kind,seq)` for filtered topics.
- **Retention** — Run retention. Worker fleet status is a separate live projection from workers.

### dispatch_outbox

- **Purpose and keys** — Recoverable publishing intent. PK `(task_id,generation)`, FK `task_id → workflow_tasks`.
- **Columns** — `generation int`, `pool text`, `correlation_id uuid`, `trace_id text?`, `available_at time`, `relay_lease_until time?`, `relay_token uuid?`, `published_at time?`, `stream_id text?`, `publish_count int`, `closed_at time?`.
- **Constraints and access** — PK is the dispatch key across all publications. Index open rows by `(pool,available_at)` and `published_at` for reconciliation. Only the matching relay token can mark publication.
- **Retention** — Keep open intents until claimed or invalidated. Prune closed rows after seven days or earlier run purge. Task generation and state still fence old deliveries.

## Consistency and recovery

### Claims and results

Under a short transaction, lock workflow, task, existing attempt if any and worker in that order. Check ownership of the service incarnation, live capacity, RUNNING workflow, READY task, exact generation and deadlines. Increment busy slots conditionally, insert the attempt, set task RUNNING, close the intent and append the event. Roll back the entire claim on contention. Return an existing claim receipt only to the same authorized claimant for an identical request. A worker must deduplicate inflight attempt IDs locally. Confirmed stale deliveries can be acknowledged without running them.

On completion verify the same live attempt and generation, settle any reservations, persist task output and context, decrement the slot, append events and resolve affected dependencies transactionally. A unique successful attempt and one winner reference protect concurrent submissions. Keep network calls outside locks. The [lifecycle](WORKFLOW_LIFECYCLE.md) defines deadline and cancellation precedence.

### Why an outbox

Publishing before commit exposes work that may roll back. Publishing after commit without a durable intent can strand READY tasks during a crash. Polling tasks directly is an alternative for local execution. For distributed delivery choose a [transactional outbox](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html) so the relay can retry independently, at the cost of a polling loop and possible duplicates.

1. Commit READY, the new generation, an event and one outbox row together. The unique pair, independent of Redis stream ID, identifies the work.
2. Reserve a bounded batch of due rows using [FOR UPDATE SKIP LOCKED](https://www.postgresql.org/docs/17/sql-select.html) and short relay leases. Commit reservations first. Use this queue technique only for work selection. Order eligible rows by task priority, ready time and ID.
3. Outside the transaction, `XADD` references and trace context. On success conditionally mark published. On failure let the reservation expire and retry with bounded backoff. A crash after publication can produce two stream IDs for the same dispatch key. Reoffering an existing key reuses its headroom allocation so a lost stream cannot permanently block a full pool.
4. Workers use `XREADGROUP` and the guarded claim. `XACK` only after a durable outcome or confirmed superseded delivery. An unknown commit response requires re-reading the receipt. Never infer execution authority from a delivery or idle time.
5. On restart or Redis loss, inspect current READY rows against open intents. Recreate missing intents and reoffer overdue published generations with no confirmed claim, subject to backpressure. Recreate lost groups before resuming. Use `XAUTOCLAIM` for idle deliveries and the independent lease sweep for expired attempts. Never steal a valid lease.
6. Recover current state from PostgreSQL and compare the latest checkpoint to subsequent events. Recompute readiness and timers without rolling back completed rows. Reconcile reserved tokens and worker slots before launching more work. During database outage pause claims, effects and acknowledgements. Resume via the same checks.

## API projection map

| API family | Primary records and derived fields |
| --- | --- |
| Sessions | `users` plus a short-lived signed cookie containing ID and session epoch. Logout increments the epoch for all sessions. |
| Agent catalog | `agent_definitions` joined to `agent_capabilities`, filtered by authenticated owner. |
| Workflow commands, validation and history | `workflows`, `workflow_tasks` and `task_dependencies`. Validation is read-only. Start locks the persisted revision. |
| Results and events | Workflow result, winning task results and ordered `execution_events`. Redact message payloads from live views. |
| Internal claims and heartbeats | `workers`, `execution_attempts` and task generation, with registered principal and lease checks. |
| Models and statistics | `model_definitions` and scoped `inference_requests`. Separate cache hits and fixtures from live calls. |
| Operational views | Worker slots, READY tasks, open `dispatch_outbox` rows, Redis group counters and inference durations. Expose unavailable samples as unknown. |
