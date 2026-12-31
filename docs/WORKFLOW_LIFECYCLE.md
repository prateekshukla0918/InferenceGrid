# Workflow, task and attempt lifecycle

State contract for the [scheduler](ARCHITECTURE.md). A workflow identifies one run, a task identifies one logical unit of work and an attempt identifies one physical execution. Phase 4 adds [distributed execution](DISTRIBUTED_EXECUTION.md). Phase 5 adds [inference accounting](INFERENCE.md). Phase 6 uses these committed rows as the recovery checkpoint.

### Current distributed profile

The database clock governs all deadlines. READY inserts an outbox row. A valid claim closes it, increments the physical attempt ordinal to match the generation and binds an authenticated worker and lease. While the workflow and task are RUNNING, heartbeats may extend that same generation before expiry. A stale worker loses API access. Its unresolved lease must still expire.

Cancellation closes waiting offers immediately. No further completion can pass the workflow lock after CANCELLING. The scheduler closes active attempts and marks the workflow CANCELLED. A workflow deadline takes precedence over a task timeout. A hard task deadline records TIMED_OUT. An earlier lease expiry records LOST. If eligible, a lost lease has an immediate handoff through RETRY_WAIT. Other retryable failures persist in RETRY_WAIT until due. The replacement has a fresh dispatch, attempt and generation. Without allowance the task fails under the existing failure policy.

A shutdown signal stops reads and drains active work with renewals. Failure to drain leaves lease expiry responsible for recovery. A late completion receives a deferred disposition and leaves the original Redis entry for inspection. Only committed result transactions mutate authoritative agent context or release successors.

The following tables are exhaustive. Every unlisted edge is invalid. A replay of an already accepted command with identical identity and content returns the recorded disposition without a second transition or event. Other illegal commands return `409 INVALID_TRANSITION`. Internal races reload state and re-evaluate eligibility.

### Current local profile

- `lifecycle.py` defines the transitions used in both profiles. Local attempts have no worker lease. A restart marks orphaned local attempts LOST and applies the same attempt cap. Only CREATED supports PATCH and DELETE.
- The start key is scoped to the workflow. Replaying the same key with the same original ETag returns current status. Changing either after admission conflicts. Repeated cancellation returns current status without a second cancellation event.
- The database clock after locking governs admission, claims and settlement. The workflow deadline begins when queued. The earlier of the workflow deadline, role timeout and node timeout caps each attempt. At equality authority expires. A late commit rolls back the proposed patch. A workflow timeout fails the run and cancels unfinished nodes. A task timeout closes TIMED_OUT and applies the failure policy.
- On cancellation the owner takes the workflow lock, persists CANCELLING and closes waiting tasks. The post-commit signal cancels local coroutines. The supervisor drains them, closes running attempts and finalizes CANCELLED. Prior successes survive. A racing result that loses authority is rejected. Built-ins cooperate with cancellation. AsyncIO cancellation cannot forcibly terminate an unrelated external operation, a running thread or code that suppresses cancellation.
- On API shutdown the supervisor drains local coroutines and leaves the checkpoint in PostgreSQL. A replacement supervisor resumes work. Keep one control plane per deployment and stop the original before starting its replacement.

## Workflow

| From | To | Guard and atomic effects |
| --- | --- | --- |
| CREATED | QUEUED | Owner starts a validated, nonempty, revision-matched definition. Freeze inputs and policy, establish deadline and reserve active-run capacity. |
| CREATED | CANCELLING | Owner cancels an unused definition. |
| QUEUED | RUNNING | Scheduler takes the admitted run before deadline, initializes eligible roots and records a checkpoint. |
| QUEUED | CANCELLING | Owner withdraws the run before scheduling. |
| QUEUED | FAILED | Admission deadline elapsed or a persisted invariant is broken. Close remaining tasks. |
| RUNNING | CANCELLING | Cancellation wins the workflow lock. Stop claims, expansion and new inference immediately. |
| RUNNING | COMPLETED | All tasks succeeded, no pending expansion or active attempt remains and required final output passes its evidence checks. |
| RUNNING | FAILED | Fatal invariant, deadline, fail-fast failure, invalid final output or exhausted independent branches with any failed task. Settle remaining tasks and attempts in the same transaction. |
| CANCELLING | CANCELLED | The scheduler closes outstanding attempts and cancels unfinished work. |

**Terminal** — COMPLETED, FAILED, CANCELLED. Restarting a terminal workflow requires a new workflow ID. No transition can leave a terminal state. A validation error before start leaves CREATED unchanged. A workflow cannot jump from QUEUED to COMPLETED.

## Logical task

New nodes begin PENDING. Persist each change and its causal event together.

| From | To | Guard and atomic effects |
| --- | --- | --- |
| PENDING | READY | RUNNING workflow, valid deadline and all direct parents SUCCEEDED, including the empty parent set. Increment generation and enqueue once. |
| PENDING | SKIPPED | A required parent FAILED or SKIPPED. Propagate transitively. |
| PENDING | CANCELLED | Cancellation, workflow deadline or fail-fast shutdown stops this branch. |
| READY | RUNNING | A current-generation claim wins. Allocate an attempt and a worker slot in the same transaction. |
| READY | CANCELLED | Withdraw an unclaimed task during shutdown. Invalidate its dispatch. |
| RUNNING | SUCCEEDED | Current live attempt returns a validated result and any required evidence. Commit the result, approved expansion and context patch atomically. |
| RUNNING | RETRY_WAIT | A retryable attempt closes with remaining attempts and sufficient time. Persist next eligible time. |
| RUNNING | FAILED | Permanent error, rejected output, attempts exhausted or insufficient retry window. |
| RUNNING | CANCELLED | Cancellation or workflow shutdown closes the active attempt without accepting its output. |
| RETRY_WAIT | READY | Due time reached, workflow still RUNNING and prerequisites satisfied. Increment generation. Inference admission checks the remaining allowance again. |
| RETRY_WAIT | CANCELLED | Owner cancellation, workflow timeout or fail-fast termination removes the timer. |

**Terminal** — SUCCEEDED, FAILED, CANCELLED, SKIPPED. A READY task cannot succeed without a claim. A FAILED task cannot be reset. A lease expiry never moves a task directly from RUNNING to READY. Each successful task has a single result slot and winning attempt.

## Execution attempt

Claiming creates a RUNNING attempt with a unique ID, ordinal, generation and hard deadline. Distributed claims also bind the worker incarnation and lease expiry. Prior attempts remain visible while a replacement waits. Heartbeat renewal changes metadata only.

| From | To | Guard and corresponding task disposition |
| --- | --- | --- |
| RUNNING | SUCCEEDED | Current lease and generation, valid output, workflow RUNNING. Task succeeds. |
| RUNNING | FAILED | Explicit provider, protocol or execution error. Classify to retry or permanently fail. |
| RUNNING | TIMED_OUT | Hard task timeout before workflow expiry. Stop this task. |
| RUNNING | LOST | Lease expires before the attempt deadline or a local supervisor disappears. Retry only if eligible. |
| RUNNING | CANCELLED | Workflow cancellation, deadline or fail-fast shutdown revokes authority. Cancel task. |

**Terminal** — SUCCEEDED, FAILED, TIMED_OUT, LOST, CANCELLED. A late result for LOST, even if otherwise correct, is fenced out. A subsequent try has a different attempt ID. A failed provider call followed by successful fallback can still belong to a single SUCCEEDED attempt.

## Failure policy and retry timing

Admission stores the API's `IG_RETRY` policy on the workflow. The default is `{"max_attempts":3,"max_delay_seconds":30}`. The attempt limit is 1–8 including the first execution. The delay cap is positive and at most 120 seconds. For failed ordinal `n`, choose a random delay between 80% and 100% of `min(2^n, max_delay_seconds)` seconds. Store the resulting PostgreSQL timestamp once. Reconfiguring the API cannot resample it. Lease loss also honors `IG_REASSIGNMENTS` and keeps its immediate handoff.

- **Transient** — Known connection failures, provider unavailability, overload, a busy inference slot and interrupted local execution can retry. A provider timeout has an uncertain outcome. After the existing bounded fallback opportunity, it closes with `UNCERTAIN_PROVIDER_OUTCOME` and no further automatic task replay.
- **Permanent** — Invalid results, forbidden operations, unsupported capabilities, invalid assignments and unclassified errors stop immediately. Admission rejects malformed definitions before any attempt exists.
- **Termination** — Cancellation, deadline expiry, exhausted tokens and usage overruns stop execution. A retry must be due before the workflow deadline. Claims and publication recheck the deadline. Each model call must pass atomic budget admission. A lost response or revoked open reservation costs the full reservation once.

A waiting task keeps its children blocked and releases its execution slot. At final failure, the failed task and its attempt history form the [dead letter](API.md). Both policies skip blocked descendants. The default `fail_fast` cancels other unfinished work. With `continue_independent`, unrelated branches can finish before the workflow fails. The owner may create a fresh draft after retry exhaustion. Previously accepted results and charges remain on the original run.

## Restart procedure

1. Bring up PostgreSQL at the current schema. Use the original execution backend, pool and approved provider configuration. For distributed execution restore Redis and the worker credentials. Start one API. A worker whose session became stale must register a new incarnation.
2. For active workflows in that profile, lock each workflow, honor cancellation and expired deadlines, recount task states and recompute pending dependencies from persisted edges and successful parents. Execution specs, generated branches, accepted results, context and token counters stay in place. The local supervisor rebuilds its heap from READY rows.
3. The distributed sweep respects current leases and processes expired attempts through the existing loss path. A live remote attempt retains its reservation until settlement or revocation. An orphaned local invocation loses its authority. The closer charges unresolved calls conservatively. Already settled usage remains intact.
4. Promote due retries under the workflow lock. Preserve existing dispatch IDs, recreate missing READY intents and let the relay reconcile expired holds and unclaimed publications. Redis stream loss can cause another delivery. Attempt generation, the single live attempt constraint and the winning result transaction prevent a second accepted result.

Inspect `workflow.recovered`, `retry.scheduled`, `retry.started` and `task.dead_lettered` in the event feed. Recovery duration covers the reconciliation transaction's work up to recording the event. Retry wait spans the previous attempt's close through the next claim, including queue delay. See the [process restart observation](DEMO_WORKFLOW.md).

Recovery requires intact PostgreSQL state and enough time and capacity before the deadline. The checkpoint covers database effects. It cannot undo or prove the outcome of an external action. New side-effecting tools need their own idempotency or reconciliation contract before automatic replay.
