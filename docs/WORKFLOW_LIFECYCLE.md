# Workflow, task and attempt lifecycle

State contract for the [scheduler](ARCHITECTURE.md). A workflow identifies one run, a task identifies one logical unit of work and an attempt identifies one physical execution. Phase 4 adds [distributed execution](DISTRIBUTED_EXECUTION.md). Phase 5 adds [inference accounting](INFERENCE.md). General retries and checkpoint restoration remain future work.

### Current distributed profile

The database clock governs all deadlines. READY inserts an outbox row. A valid claim closes it, increments the physical attempt ordinal to match the generation and binds an authenticated worker and lease. While the workflow and task are RUNNING, heartbeats may extend that same generation before expiry. A stale worker loses API access. Its unresolved lease must still expire.

Cancellation closes waiting offers immediately. No further completion can pass the workflow lock after CANCELLING. The scheduler closes active attempts and marks the workflow CANCELLED. A workflow deadline takes precedence over a task timeout. A hard task deadline records TIMED_OUT. An earlier lease expiry records LOST. With allowance left, RUNNING → RETRY_WAIT → READY occurs within a single commit. RETRY_WAIT appears in events only. The replacement has a fresh dispatch, attempt and generation. Without allowance the task fails under the existing failure policy.

A shutdown signal stops reads and drains active work with renewals. Failure to drain leaves lease expiry responsible for recovery. A late completion receives a deferred disposition and leaves the original Redis entry for inspection. Only committed result transactions mutate authoritative agent context or release successors.

The following tables are exhaustive. Every unlisted edge is invalid. A replay of an already accepted command with identical identity and content returns the recorded disposition without a second transition or event. Other illegal commands return `409 INVALID_TRANSITION`. Internal races reload state and re-evaluate eligibility.

### Current local profile

- `lifecycle.py` defines the allowed workflow, task and attempt edges. All listed workflow edges are enabled. Local tasks omit RETRY_WAIT and local attempts omit LOST. Each local claim allocates ordinal one and a generation. There are no automatic retries, leases or checkpoints. Only CREATED supports PATCH and DELETE.
- The start key is scoped to the workflow. Replaying the same key with the same original ETag returns current status. Changing either after admission conflicts. Repeated cancellation returns current status without a second cancellation event.
- The database clock after locking governs admission, claims and settlement. The workflow deadline begins when queued. The earlier of the workflow deadline, role timeout and node timeout caps each attempt. At equality authority expires. A late commit rolls back the proposed patch. A workflow timeout fails the run and cancels unfinished nodes. A task timeout closes TIMED_OUT and applies the failure policy.
- On cancellation the owner takes the workflow lock, persists CANCELLING and closes waiting tasks. The post-commit signal cancels local coroutines. The supervisor drains them, closes running attempts and finalizes CANCELLED. Prior successes survive. A racing result that loses authority is rejected. Built-ins cooperate with cancellation. AsyncIO cancellation cannot forcibly terminate an unrelated external operation, a running thread or code that suppresses cancellation. The remote-worker grace policy below is deferred.
- Graceful application shutdown closes unfinished runs with `LOCAL_INTERRUPTION` unless cancellation already won. An abrupt kill can leave QUEUED, RUNNING or CANCELLING rows with no live local supervisor. After confirming the original process has exited, inspect active state filters, deadlines, events and attempts. A stale run still consumes admission capacity. Its owner can cancel it in the restarted API and submit a fresh draft. A restart never infers success or automatically resumes work. Full recovery belongs to Phase 6.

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
| CANCELLING | CANCELLED | Nonterminal work is cancelled and any running attempt is closed, including forced close after the grace period. |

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
| RETRY_WAIT | READY | Due time reached, workflow still RUNNING, prerequisites satisfied and budget remains. Increment generation. |
| RETRY_WAIT | FAILED | Retry becomes unaffordable or cannot fit before deadline. |
| RETRY_WAIT | CANCELLED | Shutdown removes the retry timer. |

**Terminal** — SUCCEEDED, FAILED, CANCELLED, SKIPPED. A READY task cannot succeed without a claim. A FAILED task cannot be reset. A lease expiry never moves a task directly from RUNNING to READY. Each successful task has a single result slot and winning attempt.

## Execution attempt

Claiming immediately creates a RUNNING attempt with a unique ID, ordinal, worker incarnation, generation, lease expiry and hard attempt deadline. No attempt exists while waiting in a stream. Heartbeat renewal changes metadata only.

| From | To | Guard and corresponding task disposition |
| --- | --- | --- |
| RUNNING | SUCCEEDED | Current lease and generation, valid output, workflow RUNNING. Task succeeds. |
| RUNNING | FAILED | Explicit provider, protocol or execution error. Classify to retry or permanently fail. |
| RUNNING | TIMED_OUT | Attempt hard deadline reached before workflow deadline. Retry only if eligible. |
| RUNNING | LOST | Lease expires before attempt deadline or worker relinquishes unresolved work. Retry only if eligible. |
| RUNNING | CANCELLED | Workflow cancellation, deadline or fail-fast shutdown revokes authority. Cancel task. |

**Terminal** — SUCCEEDED, FAILED, TIMED_OUT, LOST, CANCELLED. A late result for LOST, even if otherwise correct, is fenced out. A subsequent try has a different attempt ID. A failed provider call followed by successful fallback can still belong to a single SUCCEEDED attempt.

## Target policy and race resolution

The following target extends the distributed profile with recovery policies. Today the scheduler uses six-second leases, immediate bounded reissue for loss only and cancellation on the next scheduler pass. Revoking an attempt closes its open token reservation once. General retry schedules and checkpoint journals remain deferred.

- **Dependency rule.** Edges are mandatory AND dependencies. A join cannot run on partial input. In the default `fail_fast` policy, a permanent task failure marks blocked descendants SKIPPED, cancels other unfinished work, closes active attempts and sets FAILED. In explicit `continue_independent` mode, skip the blocked descendants, run unrelated branches and mark the workflow FAILED when all settle. Expose successful partial artifacts with their status, never as a completed report.
- **Retry schedule.** Default three attempts total per task, including the first. For failed ordinal `n` choose seeded full jitter in `[0, min(30, 2^(n-1))]` seconds, honor a longer provider retry hint, then persist the sampled due time. Allow temporary transport errors, overload, attempt timeouts and lost workers. Deny schema errors, forbidden tools, invalid evidence, exhausted budgets and uncertain non-idempotent effects. Admission requires time for a useful retry within the remaining deadline. Every retry spends the same workflow budget.
- **Time.** Database time after locking governs decisions. Start the 600 s workflow limit at QUEUED. An attempt ends by the earlier of 120 s from claim and the workflow deadline. A renewable 30 s lease never extends a hard deadline. A provider receives a shorter bounded timeout. On evaluation prioritize committed cancellation, then elapsed workflow deadline, then attempt timeout, then lease expiry, before accepting results. At equality the deadline has elapsed. A workflow deadline produces FAILED with `DEADLINE_EXCEEDED` and cancels unfinished work.
- **Cancellation.** Under the workflow lock set CANCELLING and revoke result and renewal rights. Cancel waiting work immediately. Signal workers to stop and discard late output. Close active attempts when workers confirm or after at most 10 s, whichever comes first. The sweep finishes CANCELLED even if Redis is unavailable. Keep earlier committed results for audit. A terminal decision that committed first wins. Repeated cancel on CANCELLING or CANCELLED returns current status. Reject cancellation of COMPLETED or FAILED.
- **Serialization.** Use short PostgreSQL transactions. Lock workflow first, then affected tasks in ID order, attempts, worker and associated records in a consistent order. Re-read state, generation, active attempt ID, worker incarnation, lease and expected revision after locks. A zero-row conditional update is a conflict, never implicit success. Commit outcome, slot release, budget settlement, events and any generated dispatch intent together. No network or model call holds these locks.
- **Ambiguous success.** If the commit response is lost, look up the same attempt and canonical result digest. An identical accepted result yields the existing receipt. A different digest or old attempt cannot overwrite the winner. Acknowledge only after a durable disposition. This guarantee covers database effects. Repeated external requests require separate idempotency.

## Planned distributed restart procedure

1. A restarted worker registers a fresh incarnation. It cannot renew another incarnation's leases. The reconciler inspects pending deliveries and independently scans expired database leases. Treat a stale heartbeat as a warning until lease expiry.
2. A restarted orchestrator reads current rows, the latest consistent checkpoint revision and later events. Current rows win. Recompute ready sets, remaining bounds, due retries, cancellation grace and terminal predicates under lock. Never reset a counter or infer success from an acknowledgement.
3. Republish missing READY generations from [durable dispatch records](DATABASE.md). Leave live attempts alone. Close expired ones once, accounting conservatively for unknown provider usage. Ignore stale stream entries after confirming durable state.
4. Repeat reconciliation after any crash. Validate with duplicate claims, completion before lost acknowledgement, parallel parent completion, cancellation versus success, timer restart and Redis loss. These tests are planned for P3–P6.
