# API v1 contract

## Implemented accounts and drafts

The implementation sections describe the running API through Phase 7. Paths are relative to `/api/v1`. Outside production, generated documentation is available at `/docs` and `/openapi.json` outside this prefix. The full target contract below includes later phases.

| Method and path | Request and authorization | Response |
| --- | --- | --- |
| GET `/health/live` | Public | 200 `{status:"live"}` independent of PostgreSQL |
| GET `/health/ready` | Public | 200 `{status:"ready"}` after the database revision check and, in distributed mode, Redis PING. Otherwise 503. |
| POST `/auth/register` | Trusted Origin and `{email,password}` | 201 `User`, 409 duplicate, 403 when production signup is closed |
| POST `/auth/login` | Trusted Origin and `{email,password}` | 200 session view and `ig_session` cookie, 401 on bad credentials |
| GET `/auth/me` | Valid cookie | 200 session view including CSRF token and expiry |
| POST `/auth/logout` | Cookie, Origin and CSRF token when signed in | 204 and revoke all sessions. Missing cookie also returns 204. Invalid supplied credentials return 401. |
| POST `/workflows` | Signed-in write, `Idempotency-Key` and `Create` | 201 `Detail` with Location and ETag, 200 identical replay, 409 conflicting replay |
| GET `/workflows` | User, `limit`, `cursor` and optional workflow `state` | 200 `Page<Summary>`, invalid or foreign cursor 400 |
| GET `/workflows/{workflow_id}` | Owner | 200 `Detail` and ETag, absent or foreign 404 |
| PATCH `/workflows/{workflow_id}` | Owner write with `If-Match`, nonempty subset of `Create` | 200 updated `Detail` and incremented ETag |
| DELETE `/workflows/{workflow_id}` | Owner write with `If-Match` | 204, remove unstarted draft and its events |

- Send `Origin: http://127.0.0.1:8000` by default on register, login and cookie-authenticated writes. Include `X-CSRF-Token` from the login or me response on authenticated writes. Passwords must have 12–128 characters and at most 256 UTF-8 bytes. Errors follow the envelope below.
- `Summary = {id,name,state,provider_mode,revision,created_at}`. `Detail` adds the authored graph, limits, policy, event sequence and execution fields below. Drafts retain `CREATED` through edits. History is ordered newest first with UUID tie-breaking. A signed cursor binds owner and state filter.
- Use the quoted ETag verbatim, for example `If-Match: "1"`. Missing revision returns 428, stale revision 412, non-draft mutation 409 and missing or foreign resource 404. Every supplied field replaces the prior value, including whole graphs and limits. Null and unknown fields are rejected. Deleting the draft releases the creation key. The [decision record](DECISIONS.md) covers this extension.
- Draft storage checks node count, shapes, unique keys and edges, valid endpoints, self-links, nesting, snapshot ID syntax, time (1–600 s) and tokens (1–16,384). Agent IDs and capabilities are metadata until validation and start. Both operations check registry authorization, role-specific inputs and cycles.
- A saved draft has not passed execution admission. Model configuration is read-only. Worker and queue monitoring require distributed mode and an operator account.

## Implemented registry and history

All nine operations use the signed-in owner, existing throttling, error envelope and correlation ID. POST and PATCH require Origin and CSRF headers, including discovery. An absent session returns 401. Private IDs belonging to another owner return 404. For list operations use `limit` from 1 to 100, default 25.

| Method and path | Input | Result |
| --- | --- | --- |
| POST `/agents` | Registration below | 201 definition and ETag, 409 duplicate owner/name, 403 reserved `system.` prefix |
| GET `/agents` | Optional `capability`, `limit` and signed `cursor` | 200 `{items,next_cursor}` with current revisions. Filtering also enforces enabled and available. Cursors bind owner and filter. |
| GET `/agents/{agent_id}` | Revision UUID | 200 definition and ETag, including a historical revision if owned |
| PATCH `/agents/{agent_id}` | Quoted `If-Match` and nonempty subset of `description,config,capabilities,tool_grants,enabled` | 201 new UUID, revision and ETag. Missing precondition 428, stale 412, read-only built-in 403. |
| GET `/agents/{agent_id}/capabilities` | Revision UUID | 200 `{agent_id,version,capabilities}` |
| POST `/agents/discover` | Requirements below | 200 `{agent_id,version,required,matched_optional,priority,scope,tools}` or 404 `NO_ELIGIBLE_AGENT` |
| GET `/workflows/{workflow_id}/messages` | Exclusive `after` sequence, default 0, and `limit` | 200 `{items,next_after}` ordered by ascending workflow event sequence. Items omit payload and digest. |
| GET `/workflows/{workflow_id}/context` | Owner | 200 `{revision,entries}` keyed by interaction UUID, initially revision zero and an empty map |
| GET `/workflows/{workflow_id}/context/{task_id}` | Owner and key in this workflow | 200 `{agent_id,role,revision,updated_at,value}` or 404 for a missing key |

### Registration example

```json
{
  "name": "Fixture analyst",
  "description": "Read approved declarations",
  "role": "analysis",
  "capabilities": [
    {"capability": "analysis.text", "version": 1, "constraints": {"scope": "fixture"}},
    {"capability": "repository.inventory"}
  ],
  "config": {"priority": 20, "timeout_seconds": 10, "available": true, "scope": "fixture"},
  "tool_grants": ["fixture.read"],
  "enabled": true
}
```

A definition adds `id,version,current,builtin,protocol_version,input_schema,output_schema`. Server-defined role pairs are planner with `workflow.plan`, analysis with `analysis.text`, verifier with `evidence.verify` and synthesis with `report.compose`. Only analysis may add `repository.inventory`. Capability version defaults to 1. Configuration allows priority 0–100, timeout 1–120 seconds and either fixture or metadata scope. Capability scopes must agree. Tool grants default to empty. Only analysis and verifier in fixture scope may request `fixture.read`. Invalid combinations return 422.

Use `{"enabled":false}` to deactivate and `{"enabled":true}` against the replacement UUID to reactivate. Each supplied nested object or list replaces its predecessor, with omitted configuration fields taking defaults. A pinned old revision becomes unavailable. Refresh the definition before resubmitting a stale edit.

### Discovery example

```json
{
  "required": ["analysis.text"],
  "optional": ["repository.inventory"],
  "tools": ["fixture.read"],
  "scope": "fixture"
}
```

The [selection policy](ARCHITECTURE.md) returns one match. Discovery grants no execution authority. The host alone initializes membership and submits [messages](AGENT_PROTOCOL.md). There is no public delegation, raw message submission or context write route.

## Implemented local execution

All paths in this table sit under `/api/v1/workflows`. Every lookup uses the session owner. POST requests require trusted Origin and CSRF headers. Missing sessions return 401 and foreign IDs return 404. The normal error envelope and correlation UUID apply. See `scripts/dag_smoke.py` for a runnable two-owner client.

| Operation | Request and behavior |
| --- | --- |
| POST `/validate` | Send the complete draft. Returns 200 with `valid`, topological `ordered_keys` and `effective_limits`. Does not create a workflow. Invalid graph, inputs, capabilities or budget return 422. |
| POST `/{workflow_id}/start` | Empty body, `Idempotency-Key` and quoted `If-Match`. Initial 202 returns QUEUED detail. Identical replay returns 200 with current detail. Conflicting command 409, stale draft 412, missing revision 428, active capacity 429. |
| GET `/{workflow_id}` | 200 status and ETag. Includes `counts_by_state`, `generated_count`, `event_seq`, queued, started, cancellation and finish times, deadline and error code. Includes `tokens_reserved` and `tokens_used`. |
| GET `/{workflow_id}/tasks` | Ascending task UUID with optional exclusive UUID `after`. Each item includes node key, agent, capability, dependencies, remaining count, priority, state, revision, timing, nullable `retry_at`, attempt count, safe error and accepted result. |
| GET `/{workflow_id}/tasks/{task_id}` | A single owned task, 404 for a key from another workflow. |
| GET `/{workflow_id}/tasks/{task_id}/attempts` | Ascending ordinal with exclusive integer `after`. Includes generation, revision, state, timing, deadline, safe failure code, nullable `failure_class` and `stop_reason`. History includes all earlier generations. |
| POST `/{workflow_id}/cancel` | Empty body. 202 while CANCELLING, 200 if already CANCELLED and 409 if COMPLETED or FAILED. Accepts an unused CREATED draft too. |
| GET `/{workflow_id}/results` | Before settlement returns 409. Then 200 with state, provider mode, complete flag, nullable report and task outcomes. Failed or cancelled workflows retain accepted partial artifacts with a null final report. |
| GET `/{workflow_id}/events` | Ascending sequence with exclusive integer `after` and optional exact `topic` such as `task.ready`. Returns metadata, timestamps, correlation and a consistent `high_watermark`. |

Lists use `limit` 1–100, default 25, and `{items,next_after}`. Use the last returned cursor when present. The status graph stays as authored. Read the task list to see committed expansion.

### Executable inputs

Keep the draft node schema and pass a current owner agent UUID. `limits.concurrency` is 1–4, default 2. `timeout_seconds` is 1–120 on each node, default 120, capped by the agent timeout and the workflow limit of 1–600 seconds. Use `provider_mode=test` or `provider_mode=ollama` with an approved local model. All inputs may omit `snapshot_id` or use `fixture-v1` or the current bundled fixture digest. No arbitrary paths or checkout instructions are accepted.

- `workflow.plan` takes a nonblank `question` and optional `goal` and `expand`. A graph may have one root planner. Expansion may request distinct `architecture`, `dependencies` and `performance` topics.
- `analysis.text` accepts optional `topic` and `claim`. `repository.inventory` additionally requires that registered capability. Analysis and verification require `fixture.read`. Independent analysis roots and disconnected components are supported.
- `evidence.verify` takes `{}` and derives inputs from direct analysis parents, including approved expansion. `report.compose` takes `{}` and one direct verifier parent. At most one synthesis node is allowed. Inputs and outputs are validated against the pinned role. See the [message budget](AGENT_PROTOCOL.md).

## Implemented distributed operations

Distributed mode adds three operator reads alongside the shared routes. A signed session with the PostgreSQL `operator` role is required. Registration of ordinary users always grants `owner`. No public role promotion exists.

| Method and path | Result |
| --- | --- |
| GET `/workers` | Registered identities for this pool, process instance, name, creation and heartbeat timestamps, capabilities, protocol, state, capacity, active and free slots. |
| GET `/workers/{worker_id}` | Same record or 404. |
| GET `/metrics/queues` | Broker status, backlog and pending when reachable, registered, available, busy and stale workers, active and free slots, open offers, failures, repeats, expired leases and replacement generations. `reclaimed_tasks` counts dispatch generations above one. `reclaimed_deliveries` counts acquired leases marked as reclaimed. Cumulative counts include historical rows. |

Owners still use the existing workflow endpoints with unchanged cookie and CSRF rules. Attempt views include nullable `worker_id`, `dispatch_id`, `stream_id`, `renewed_at` and `lease_until`. Workflow events include generation, acquisition metadata and duration where applicable. Foreign reads return 404. `/health/live` reports process availability. `/health/ready` requires revision `0007` and adds a Redis PING only in distributed mode. No available workers can coexist with a ready API.

### Private HTTP on the loopback API

These POST routes are registered only for distributed execution and omitted from public OpenAPI. They use bearer credentials independently of owner cookies. See typed bodies in `packages/inferencegrid/distributed/protocol.py`.

| Path | Contract |
| --- | --- |
| `/internal/workers` | Bootstrap bearer and instance UUID, name, matching pool, protocol 1.0, capacity 1–4 and all five supported skills. Returns 201 with worker UUID and session token once. A reused instance or live name conflicts. |
| `/internal/workers/{worker_id}/heartbeat` | Session bearer and `X-Worker-Instance` on this and subsequent calls. Send mode active, drain or offline and up to four active attempt IDs with generations. Returns only authorized IDs. |
| `/internal/workers/{worker_id}/claim` | Typed dispatch, stream ID and reclamation flag. Returns execute with scoped work, defer for unresolved authority or ack for a resolved entry. |
| `/internal/workers/{worker_id}/finish` | Attempt ID, generation and typed output or null for execution failure. An optional `failure` accepts only `NETWORK_FAILURE`. The server checks the inference ledger. Returns ack after disposition or defer when authority is absent. A lost response leaves the message pending. |

Invalid credentials return 403, malformed bodies or missing headers 422, and transaction conflicts 409. The [control-plane design](DISTRIBUTED_EXECUTION.md) explains how deferred entries are rechecked.

## Implemented inference operations

| Path under `/api/v1` | Access and behavior |
| --- | --- |
| GET `/models` | Operator. Configured model metadata and current health, including disabled, missing and revision mismatch. |
| GET `/workflows/{workflow_id}/inference` | Owner. Ordered calls with attempt, generation, model revision, routing reasons, timing, cache and token accounting. A foreign workflow returns 404. |
| GET `/metrics/inference` | Operator. Cumulative counts, hits, failures, active reservations, charges and mean successful generation latency by mode, tag and revision. |
| POST `/internal/workers/{worker_id}/infer` | Distributed worker bearer and instance header. Accepts only the assigned `attempt_id` and `generation`. Returns a validated suggestion. No worker-supplied prompt, counters or model selection. |

[Inference configuration](INFERENCE.md) is controlled at startup. Generation does not grant authority to commit a task. Use the existing finish path and lease.

## Implemented recovery operations

| Path under `/api/v1` | Contract |
| --- | --- |
| GET `/workflows/{workflow_id}/dead-letters` | Owner. Returns a list of terminal task failures with workflow and task IDs, node key, failure time, class, safe code, stop reason and ordered attempts. Foreign workflow returns 404. |
| POST `/workflows/{workflow_id}/dead-letters/{task_id}/redelivery-draft` | Owner with CSRF and `Idempotency-Key`. Empty body. Only a FAILED run with an attempt or reassignment limit qualifies. Returns 201 for a new draft, 200 for the same key, 409 for an ineligible failure or 404 for a missing or foreign record. |
| GET `/metrics/recovery` | Operator. Cumulative retry starts, average wait in ms, dead letters, distinct recovered workflows, recovery count, average reconciliation time in ms and attempt counts by failure class. Empty averages are null. |

Redelivery copies the authored graph and limits into a new workflow. Review the entire draft before using the ordinary start endpoint. That explicit start runs the whole graph with a fresh allowance. No endpoint reopens a terminal run or modifies its accepted results. The [lifecycle](WORKFLOW_LIFECYCLE.md) defines the recovery events and timing.

Production signup requires explicit opt-in. Draft creation and redelivery share a 12-attempt per-owner minute window. Session reads consume the regular owner allowance. The API returns 408 on a body read exceeding ten seconds. See [production boundaries](SECURITY.md).

## Implemented dashboard reads

- **GET `/overview`** returns the current execution backend, owner-only workflow and task counts keyed by state, inference calls, hits, charged tokens and seven calendar days of workflow starts in UTC. Missing state keys mean zero. A start is the first transition into the queue. Infrastructure totals remain on the separate operator routes.
- **WebSocket `/workflows/{workflow_id}/stream?after=0`** requires an explicitly allowed browser Origin, the session cookie and workflow ownership. The cursor is exclusive. Each text frame is the unfiltered REST events page with `items`, `next_after` and `high_watermark`. Pages contain up to 100 events. Empty pages act as heartbeats. Agent entries describe activity without exposing private context or message bodies.

The API rechecks ownership and session validity before every page. Invalid handshakes are denied before upgrade. After upgrade, session revocation closes with 4401, a missing workflow with 4404 and a cursor beyond the watermark with 4400. Client data frames violate the read-only protocol. All writes still use REST with CSRF protection.

The client keeps the highest contiguous workflow sequence. On disconnect it replays `GET /workflows/{workflow_id}/events?after=N&limit=100` and retries the socket with capped exponential backoff. Pages may overlap. Drop duplicates, reject gaps and resume at the last good sequence. Connection limits are four per user, 64 per API process and 20 connection attempts per user per minute.

## Full target contract

All paths below are relative to `/api/v1`, including future private routes and WebSocket upgrades. JSON uses UTF-8, UUID strings, UTC RFC 3339 timestamps and integer counters. A suffix `?` denotes an optional field. Names in braces in paths are UUIDs. Reject malformed IDs, extra fields and oversized input. The [database map](DATABASE.md) identifies record sources.

## Conventions

- **Public** permits registration and login with rate limits and same-origin checks. **User** requires a signed, expiring HttpOnly cookie, an enabled account and matching session epoch. Require CSRF header and trusted Origin for cookie-authenticated mutations. **Owner** adds a database ownership predicate on every resource, nested ID, replay and subscription. Derive owner from the session. Return 404 for missing or foreign private objects.
- **Operator** requires an explicit account role for fleet and global catalog administration. **Worker** requires a separate service credential on the internal listener, bound to the registered principal, incarnation and pool. Browser credentials never authorize internal requests.
- Default lists use `limit=25`, range 1–100, and opaque `cursor` bound to the caller, resource, ordering and filters. Return `Page<T> = {items: T[], next_cursor: string|null}` using descending creation time and ID as tie-breaker. Events instead use ascending `seq` and exclusive `after`. Reject invalid cursors with 400. Do not return raw provider, tool or message bodies.
- Accept `Idempotency-Key` of 1–128 printable characters for commands that require it. Store a canonical body digest with the scoped key. Check a replay before revision checks, after authorization. Same key and digest returns the existing resource and current status with 200, changed digest returns 409. Keys live with the run. No cross-owner reuse of responses. Reads and validation have no side effects.
- Common failures are 400 malformed JSON or cursor, 401 missing/invalid identity, 403 forbidden role or CSRF failure, 404 hidden or absent resource, 409 state or key conflict, 412 stale `If-Match`, 413 over 256 KiB, 422 invalid schema, graph or budget, 428 missing required revision, 429 capacity or rate limit with `Retry-After`, and 503 unavailable dependency. 500 responses contain no stack trace. Use `X-Correlation-ID` on every response.

```json
{
  "error": {
    "code": "GRAPH_CYCLE",
    "message": "A dependency cycle prevents execution.",
    "fields": [{"path": "edges", "reason": "cycle through inventory"}],
    "retryable": false,
    "correlation_id": "10000000-0000-4000-8000-000000000001"
  }
}
```

## Sessions

| Method and path | Access and input | Success and behavior |
| --- | --- | --- |
| POST `/auth/register` | Public, `{email, password}` | 201 `User`. Validate normalized email and password policy. 409 for unavailable identity. No caller-selected role. |
| POST `/auth/login` | Public, `{email, password}` | 200 `{user: User, csrf_token, expires_at}` and session cookie. Generic 401 on failure. Each login issues a fresh cookie. |
| POST `/auth/logout` | User, empty body | 204, increment session epoch and clear cookie. This revokes all devices. An already absent cookie returns 204 without changes. |
| GET `/auth/me` | User | 200 `{user: User, csrf_token, expires_at}` for the current session. |

`User = {id, email, role}`. Use a 12–128 character password policy with a byte limit before hashing. Never reflect passwords or password hashes. Authentication responses use `Cache-Control: no-store`.

## Agents

`AgentInput = {name, role, capabilities: Capability[], config: object, tool_grants: string[]}`. `Capability = {capability: string, version: positive integer, constraints: object}`. `Agent` adds `id, version, enabled`. Check capability names and role against a known registry, deduplicate versions, validate typed settings and restrict tool grants to a server allowlist. No executable code or arbitrary endpoints.

| Method and path | Access and input | Success and behavior |
| --- | --- | --- |
| POST `/agents` | User, `AgentInput` | 201 `Agent` version 1. 409 duplicate owner/name. |
| GET `/agents` | User, optional `capability` and pagination | 200 `Page<Agent>` of caller's latest definitions, filtered by enabled capability when requested. |
| GET `/agents/{id}/capabilities` | Owner | 200 `{agent_id, version, capabilities: Capability[]}`. |
| PATCH `/agents/{id}` | Owner, `If-Match` version, subset of `{config, tool_grants, capabilities, enabled}` | 201 new `Agent` revision and ETag. Lock latest revision, reject stale edits with 412. Existing runs retain pinned IDs subject to revocation. |

## Workflow schemas

`Graph = {nodes: Node[], edges: Edge[]}`. `Node = {key, agent_id, capability, priority, input}`. Keys match `^[a-z][a-z0-9_]{0,63}$`, priority is an integer 0–100 and input matches the registered capability schema. `Edge = {parent, child}` references node keys. Check 1–32 unique nodes, no duplicate edges, self-links, absent endpoints or cycles, authorized pinned agent IDs, supported capabilities and scoped data references. Reject raw filesystem paths and network URLs as snapshot IDs.

`Create = {name, graph, provider_mode, failure_policy?, limits?}`. Name length 1–100. Require explicit `test` or `ollama` in MVP. Default `fail_fast` or explicit `continue_independent`. Optional limits can lower [server ceilings](AGENT_PROTOCOL.md). Resolve defaults before hashing and persist the exact admitted definition. The following one-node example assumes a previously authorized snapshot and inventory agent.

```json
{
  "name": "Inventory a pinned fixture",
  "provider_mode": "test",
  "failure_policy": "fail_fast",
  "limits": {"timeout_seconds": 300, "token_budget": 4096},
  "graph": {
    "nodes": [{
      "key": "inventory",
      "agent_id": "00000000-0000-4000-8000-000000000040",
      "capability": "repository.inventory",
      "priority": 50,
      "input": {"snapshot_id": "fixture-v1", "paths": ["src/"]}
    }],
    "edges": []
  }
}
```

`Run = {id, name, state, revision, provider_mode, created_at, queued_at, started_at, finished_at, deadline, error_code}`. Unset times and error are null. Return an ETag based on revision. `Status` extends Run with `{counts_by_state, tokens_used, tokens_reserved, event_seq}`. `TaskView = {id, node_key, state, attempts, error_code, result?}`.

| Method and path | Access and input | Success and behavior |
| --- | --- | --- |
| POST `/workflows/validate` | User, `Create` | 200 `{valid: true, ordered_keys, effective_limits}` or 422 with field errors. Resolve visibility as for creation. No durable run. |
| POST `/workflows` | User, `Create` and required `Idempotency-Key` | 201 `Run` in CREATED and Location. Store graph and create key atomically. Replay uses owner and key. |
| POST `/workflows/{id}/start` | Owner, empty body, required `Idempotency-Key` and `If-Match` revision | 202 `Status` in QUEUED. Revalidate frozen graph and grants inside admission. Only CREATED can start. Replay uses workflow and key. A different key after admission returns 409. |
| GET `/workflows/{id}` | Owner | 200 `Status`. Counts and event watermark reflect a consistent read. |
| POST `/workflows/{id}/cancel` | Owner, empty body | 202 `Status` in CANCELLING. Retry while cancelling returns 202, CANCELLED returns 200, other terminal states return 409. No duplicate signals. |
| GET `/workflows/{id}/results` | Owner | 200 `{state, provider_mode, complete, report, tasks: TaskView[]}` when terminal. Failed/cancelled runs expose scoped partial results with `complete=false` and null report. 409 before settlement. |
| GET `/workflows` | User, pagination and optional `state` | 200 `Page<Run>`. Execution history includes all owned runs, one per ID. |
| GET `/workflows/{id}/events` | Owner, `after` nonnegative sequence default 0, `limit` and optional topic | 200 `{items: Event[], next_after, high_watermark}`. 410 for a cursor outside retained history of an accessible run. |

Example response to the first accepted start, with an illustrative server clock.

```json
{
  "id": "00000000-0000-4000-8000-000000000010",
  "name": "Inventory a pinned fixture",
  "state": "QUEUED",
  "revision": 2,
  "provider_mode": "test",
  "created_at": "2026-12-30T08:59:00Z",
  "queued_at": "2026-12-30T09:00:00Z",
  "started_at": null,
  "finished_at": null,
  "deadline": "2026-12-30T09:05:00Z",
  "error_code": null,
  "counts_by_state": {"PENDING": 1},
  "tokens_used": 0,
  "tokens_reserved": 0,
  "event_seq": 2
}
```

## Proposed future worker control

`WorkerView = {id, pool, state, capacity, busy, last_seen_at}`. Never return service credentials. Heartbeat times come from the server. Enforce the [lease rules](WORKFLOW_LIFECYCLE.md) for every attempt operation.

| Method and path | Access and input | Success and behavior |
| --- | --- | --- |
| POST `/internal/workers` | Worker, `{incarnation: UUID, pool, capacity: int}` | 201 `WorkerView`. Match provisioned pool and positive capacity ceiling. Same principal/incarnation and settings returns 200, changed settings 409. |
| POST `/internal/workers/{id}/heartbeat` | Bound worker, `{seq, active_attempt_ids, draining: boolean}` | 200 `{state, renewed: [{attempt_id, lease_until}], revoked: UUID[]}`. Only increasing sequence renews live owned leases. Repeated sequence cannot extend time. |
| GET `/workers/{id}` | Operator | 200 `WorkerView` derived from the incarnation and active attempts. |
| POST `/internal/workers/{id}/claims` | Bound worker, `{task_id, generation}` | 201 `{attempt_id, workflow_id, deadline, lease_until, input, context_revision, grants}`. Same live claimant replay 200. Stale or busy 409 with distinct reason. Check generation and capacity transactionally. |
| POST `/internal/attempts/{id}/messages` | Assigned worker, [envelope](AGENT_PROTOCOL.md) | 201 `{message_id, disposition}`. Deduplicate by message ID, return 200 on identical replay. Stage result-related writes until outcome. |
| POST `/internal/attempts/{id}/inference` | Assigned worker, `{call_id, try_no, requirements, input_digest, token_bound, cache_status}` | 201 `{request_id, model_id, reserved_tokens, deadline}` after policy checks, or 422 for budget denial. Reuse identical call/try receipt. Never issue a second provider call for an ambiguous receipt. |
| POST `/internal/inference/{id}/settle` | Assigned worker, `{status, input_tokens?, output_tokens?, usage_source, error_code?}` | 200 `{request_id, status, charged_tokens}`. Record exact or conservative usage once. Conflict on incompatible replay. |
| POST `/internal/attempts/{id}/outcome` | Assigned worker, `{generation, result_message_id}` or `{generation, failure_message_id}` | 200 `{attempt_id, state, task_state, event_seq}` after committed disposition. Match the staged message, validate fence and canonical digest. Identical replay returns receipt. Stale fence 409. |

A 409 on a transiently full worker is not permission to discard work. Leave it pending. Acknowledge only a durable outcome or a confirmed obsolete delivery. Expired reservations are reconciled by the server.

## Proposed extended model management and observability

`ModelInput = {provider, name, revision, adapter_ref, capabilities, context_tokens, max_output_tokens, priority, policy}`. Validate against approved adapters, positive limits, known capability schema and local data policy. `ModelView` exposes only `id, provider, name, revision, capabilities, context_tokens, max_output_tokens, health, checked_at`.

For interval queries accept UTC `from` inclusive and `to` exclusive, default the last hour, maximum 24 hours, with `from < to`. Filter inference records by `started_at`. Count dispatched invocations separately from cache hits and pre-dispatch rejections. Derive latency from finished calls and token totals from settled `charged_tokens`. Return zero counts and null undefined ratios or percentiles for empty intervals.

| Method and path | Access and input | Success and behavior |
| --- | --- | --- |
| POST `/models` | Operator, `ModelInput` | 201 `ModelView`, 409 on duplicate provider/name/revision. Reject arbitrary URLs or credentials. |
| GET `/models` | User, pagination and optional `capability` | 200 `Page<ModelView>` of enabled policy-visible versions. |
| GET `/models/{id}/capabilities` | User, visible model | 200 `ModelView`, 404 when hidden. |
| GET `/models/{id}/stats` | User, visible model and interval | 200 `{calls, failures, cache_hits, tokens, p95_ms}` scoped by workflow owner through attempts. Group by adapter kind. |
| GET `/metrics/queues` | Operator | 200 `{as_of, ready, oldest_ready_ms, unpublished, pending, group_lag}`. Flag unavailable Redis fields as null. |
| GET `/metrics/workers` | Operator | 200 `{as_of, online, suspect, draining, busy_slots, total_slots}`. |
| GET `/metrics/inference` | Operator, interval | 200 `{from, to, series: [{adapter_kind, model_id, calls, failures, tokens, p95_ms, cache_hits}]}`. No raw requests. |

## Proposed multiplexed WebSocket subscriptions

This design is deferred. Use the single-workflow stream above for the current dashboard.

Upgrade `GET /api/v1/ws` with an authenticated same-origin session. Validate Origin and session before 101, check role and ownership per subscription and delivery, and close on revocation. No tokens in query strings. Only subscribe, unsubscribe and progress frames are accepted. Mutations remain REST commands.

```json
{
  "op": "subscribe",
  "workflow_id": "00000000-0000-4000-8000-000000000010",
  "topics": ["workflow", "agent", "inference"],
  "after": 2
}
```

`Event = {workflow_id, seq, topic, kind, created_at, correlation_id, data}`. Derive topic from event kind. Send workflow state changes, agent message metadata and inference activity for the specified owner. Use increasing workflow sequence, deduplicate by `(workflow_id,seq)` and resume from the last processed cursor via REST or subscription. A filtered topic may skip numbers. Read committed history up to a watermark then tail higher sequences, rechecking the durable log across reconnects.

The operator-only `worker` topic uses `{op:"subscribe",topics:["worker"]}` without a workflow ID. Send current `WorkerView` snapshots and live changes with `as_of`. Refresh snapshots on reconnect. Bound each outbound buffer to 100 events, disconnect slow clients with 1013 and reject policy violations with 1008. Do not promise lossless socket delivery.
