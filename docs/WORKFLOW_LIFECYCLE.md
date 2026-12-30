# Workflow, task and attempt lifecycle

Proposed state contract for the [scheduler](ARCHITECTURE.md). One workflow identifies one run, one task identifies one logical unit of work, and an attempt identifies one physical execution. A Redis delivery may create zero attempts. Retries create new attempts for the same task.

The following tables are exhaustive. Every unlisted edge is invalid. A replay of an already accepted command with identical identity and content returns the recorded disposition without a second transition or event. Other illegal commands return `409 INVALID_TRANSITION`. Internal races reload state and re-evaluate eligibility.

Phase 1 exposes the state names as typed enums. Only initial creation in CREATED, revision-checked editing within CREATED and deletion of an unstarted record are implemented. Deletion is a storage operation. No execution transition is enabled.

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

## Policy and race resolution

- **Dependency rule.** Edges are mandatory AND dependencies. A join cannot run on partial input. In the default `fail_fast` policy, a permanent task failure marks blocked descendants SKIPPED, cancels other unfinished work, closes active attempts and sets FAILED. In explicit `continue_independent` mode, skip the blocked descendants, run unrelated branches and mark the workflow FAILED when all settle. Expose successful partial artifacts with their status, never as a completed report.
- **Retry schedule.** Default three attempts total per task, including the first. For failed ordinal `n` choose seeded full jitter in `[0, min(30, 2^(n-1))]` seconds, honor a longer provider retry hint, then persist the sampled due time. Allow temporary transport errors, overload, attempt timeouts and lost workers. Deny schema errors, forbidden tools, invalid evidence, exhausted budgets and uncertain non-idempotent effects. Admission requires time for a useful retry within the remaining deadline. Every retry spends the same workflow budget.
- **Time.** Database time after locking governs decisions. Start the 600 s workflow limit at QUEUED. An attempt ends by the earlier of 120 s from claim and the workflow deadline. A renewable 30 s lease never extends a hard deadline. A provider receives a shorter bounded timeout. On evaluation prioritize committed cancellation, then elapsed workflow deadline, then attempt timeout, then lease expiry, before accepting results. At equality the deadline has elapsed. A workflow deadline produces FAILED with `DEADLINE_EXCEEDED` and cancels unfinished work.
- **Cancellation.** Under the workflow lock set CANCELLING and revoke result and renewal rights. Cancel waiting work immediately. Signal workers to stop and discard late output. Close active attempts when workers confirm or after at most 10 s, whichever comes first. The sweep finishes CANCELLED even if Redis is unavailable. Keep earlier committed results for audit. A terminal decision that committed first wins. Repeated cancel on CANCELLING or CANCELLED returns current status. Reject cancellation of COMPLETED or FAILED.
- **Serialization.** Use short PostgreSQL transactions. Lock workflow first, then affected tasks in ID order, attempts, worker and associated records in a consistent order. Re-read state, generation, active attempt ID, worker incarnation, lease and expected revision after locks. A zero-row conditional update is a conflict, never implicit success. Commit outcome, slot release, budget settlement, events and any generated dispatch intent together. No network or model call holds these locks.
- **Ambiguous success.** If the commit response is lost, look up the same attempt and canonical result digest. An identical accepted result yields the existing receipt. A different digest or old attempt cannot overwrite the winner. Acknowledge only after a durable disposition. This guarantee covers database effects. Repeated external requests require separate idempotency.

## Restart procedure

1. A restarted worker registers a fresh incarnation. It cannot renew another incarnation's leases. The reconciler inspects pending deliveries and independently scans expired database leases. Treat a stale heartbeat as a warning until lease expiry.
2. A restarted orchestrator reads current rows, the latest consistent checkpoint revision and later events. Current rows win. Recompute ready sets, remaining bounds, due retries, cancellation grace and terminal predicates under lock. Never reset a counter or infer success from an acknowledgement.
3. Republish missing READY generations from [durable dispatch records](DATABASE.md). Leave live attempts alone. Close expired ones once, accounting conservatively for unknown provider usage. Ignore stale stream entries after confirming durable state.
4. Repeat reconciliation after any crash. Validate with duplicate claims, completion before lost acknowledgement, parallel parent completion, cancellation versus success, timer restart and Redis loss. These tests are planned for P3–P6.
