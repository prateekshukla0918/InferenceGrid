# Agent protocol v1

## Scheduled local profile · Phase 3

The scheduler extends the typed local envelope with `task.assign` for an admitted node. The payload binds a physical attempt UUID, the frozen `Task`, ordered direct parent UUIDs and generation depth. The envelope `task_id` is now the logical task UUID. The bus requires a matching live attempt, generation, deadline, workflow correlation, assigned agent, exact task input and durable parents. A Phase 2 direct submission cannot enter a scheduled run.

The host mediates assignments through the pinned coordinator identity. A graph without a planner uses its first eligible definition as the local address for replies. This conveys no expansion rights. The first assignment for a root has no cause. A dependent assignment references its last accepted parent result and names **all** required parents. The bus requires their complete set of successful receipts. The child gets its own deadline within the workflow window. Replies preserve its deadline and causal chain.

An ordinary task exchanges assignment, acceptance, context update and result. Verification adds a request and response. Six tasks with one verification cost 26 messages. Admission reserves room conceptually for expansion and rejects any template above 64 messages before queueing. Thus the 32-node structural bound can be tightened by the message budget. An exception can produce a sanitized failure. Cancellation and timeouts are authoritative workflow and task events even when there is no remaining delivery window.

Multi-source verification carries one analysis UUID and a bounded list of additional analysis UUIDs. Inputs derive from graph edges. Synthesis uses those same keys plus the verifier key. Detached role inputs are read under grants before execution. For a stale base revision the host explicitly rereads every consumed entry and checks that the destination is unused. It may then rebase a disjoint append. Changed inputs or an occupied destination reject the result. The bus still checks the latest revision inside the transaction.

The planner may return its approved `expand` topics once. The scheduler admits only whitelisted analysis branches at depth one. No worker endpoints, distributed retries or peer sockets are involved.

## Implemented local profile · Phase 2

The [local engine](ARCHITECTURE.md) uses `inferencegrid.protocols.agents.Envelope` and the envelope fields in the table below. Every local message has a `task_id`, including discovery and cancellation. It identifies one interaction in an owned workflow. It does not identify a scheduled task or execution attempt. The host supplies the authenticated local actor separately and checks its active revision on every submission. A message cannot grant authority.

### Local exchange

| Message | Local payload and transition |
| --- | --- |
| `capability.discover` | Planner to itself once, with `required` set to `["workflow.plan"]`. Discovery calls use typed `Needs` with optional skills, tools and scope. |
| `task.delegate` | Planner to an eligible specialist after the root result. Includes the skill, depth and a typed `task` with requirements and role input. |
| `task.accept` | Assigned specialist to planner, with the current `context_revision`. |
| `verification.request` | Planner to assigned verifier after acceptance, with snapshot and ordered finding UUIDs from the assigned analysis. |
| `verification.result` | Verifier to planner. Each requested ID has one verdict of `verified`, `rejected` or `insufficient` and a reason. The bus reopens the pinned fixture and rejects any verdict that conflicts with the source. |
| `context.update` | Assigned role to planner, proposing a typed output at its own task UUID namespace and a `base_revision`. The verifier must use its accepted decision payload. |
| `agent.result` | Assigned role to planner. Includes workflow, task, agent, success status, output matching the patch, revision, evidence, warnings, errors and completion time. |
| `agent.failure` | Assigned role returns a safe code and fixed detail. The host returns a failed result with no output. No patch is published. |
| `cancellation` | Planner to assigned agent on an open exchange. A task cancellation ends its chain. A workflow cancellation blocks subsequent new messages. No draft state transition occurs. |

The root input carries a snapshot digest, a question up to 256 characters and a goal of `analysis`, `verification` or `report`. The three possible plans are prefixes of `analysis.text`, `evidence.verify`, `report.compose` in that order. A local delegation payload has this shape, with the snapshot taken from the bundled fixture.

```json
{
  "capability": "analysis.text",
  "depth": 1,
  "task": {
    "requirements": {
      "required": ["analysis.text"],
      "optional": ["repository.inventory"],
      "scope": "fixture",
      "tools": ["fixture.read"]
    },
    "input": {
      "snapshot_id": "4b645316218883b84525ca9adb0bb182a7e457bca0ce654cdcf0c03d78f0cc0e",
      "claim": "The service runs in two regions."
    }
  }
}
```

Verification input names the analysis interaction. Synthesis input names both analysis and verification. The host checks that the review belongs to that analysis and reconstructs the allowed partition before accepting a report. See [observations and evidence](DEMO_WORKFLOW.md).

### Local admission, concurrency and errors

- `canonical` emits compact sorted UTF-8 JSON. `decode` rejects over 64 KiB before parsing, duplicate keys, more than eight nested containers, missing envelope fields, unknown fields and versions other than `1.0`. The in-process bus receives typed objects and revalidates their fields, payload class and encoded size. Use UTC timestamps. New messages cannot be more than five seconds in the future or extend the parent or grant deadline.
- `correlation_id` follows the entire review. `causation_id` points to the accepted parent, null only for the root. Each assignment uses a new task UUID and each subsequent step must follow its own latest receipt. One actor cannot send another actor's reply. A closed task cannot be reopened.
- The bus locks the workflow and checks owner, actor, recipient and active pins before deduplication. An exact replay returns the original sequence even after the delivery window, without a new effect. Changed content under an existing ID returns `MESSAGE_CONFLICT`. Other workflows cannot replay that ID for a receipt. A retired participant gets `AGENT_UNAVAILABLE` and a disallowed role or unpinned participant gets `AGENT_DENIED`.
- Only the planner may create a child, so effective depth is one or zero if constrained further. No recursive calls or equivalent assignments with the same skill and input. Limits are 16 generated tasks, 32 total including draft nodes, 64 accepted messages, 32 pinned participants and at most 600 seconds from initialization, shortened by the draft timeout. Each handler runs once with a 1–120 second cap and the remaining deadline. A missing candidate returns `NO_ELIGIBLE_AGENT`. Exceeding a limit stops that operation. There are no model turns or token charges.
- Context starts empty at revision zero. Each task publishes one immutable output with its agent ID, role, UTC update time and new revision. Agents read their own entries. The planner reads all, analysts read the plan, verifiers read analysis, and synthesis reads analysis and verification. The owner gets an authenticated projection. Absent keys return `CONTEXT_MISSING`. An oversized aggregate fails with `CONTEXT_TOO_LARGE` above 128 KiB.
- An optimistic expected revision is checked under a refreshed PostgreSQL row lock. Two writers at the same revision cannot both succeed. After `STALE_CONTEXT`, read the new version and explicitly revalidate a disjoint proposal before retrying. A savepoint protects the receipt, event and patch. The delegator groups publication and its final reply in a second enclosing savepoint. Durability requires caller commit. There is no autonomous retry, distributed delivery or exactly-once execution guarantee.

## Planned worker profile

The remaining sections preserve the Phase 0 target for future worker assignments. The examples with attempt IDs, scheduler calls, reference-only task inputs and token reservations are proposals. They are not accepted by the local profile. Workers will require an authenticated assignment and separately versioned compatibility checks.

### Envelope

| Field | Wire type | Rule |
| --- | --- | --- |
| `message_id` | UUID string | Globally unique immutable idempotency key. |
| `workflow_id` | UUID string | Mandatory owner and authorization boundary. |
| `task_id` | UUID string or null | Required except workflow-level discovery and cancellation. Delegation references an admitted target node or one created in the same transaction. |
| `sender_agent_id` | UUID string | Resolve from the authenticated worker's active assignment. Only the engine may originate a system-mediated delivery on behalf of an authorized role. |
| `recipient_agent_id` | UUID string | Enabled agent in the same owner scope with an allowed role. Discovery addresses the registered planner acting as coordinator. |
| `message_type` | enum string | One of the types below. |
| `correlation_id` | UUID string | Stable across an exchange and all its replies. |
| `causation_id` | UUID string or null | Null only for a root. Otherwise references an earlier accepted message in the same workflow and correlation chain. |
| `protocol_version` | string | Start with `1.0`. Reject unsupported versions before decoding payloads. |
| `created_at` | RFC 3339 UTC string | Record server receipt separately and reject impossible future times beyond clock tolerance. |
| `deadline` | RFC 3339 UTC string | After creation, still live at acceptance and no later than the parent and workflow deadlines. |
| `payload` | JSON object | Strict discriminated schema for this message type. References resolve only within authorized data. |

### Types and minimum payloads

| Type | Required payload fields | Semantics |
| --- | --- | --- |
| `capability.discover` | `required: string[]`, `constraints: object` | Engine returns authorized matches in deterministic ID order to the coordinator. No execution. |
| `task.delegate` | `capability: string`, `depth: integer`, `input_ref: string` | Propose a bounded assignment. Verify depth from ancestry and eligible recipient. |
| `task.accept` | `attempt_id: UUID`, `context_revision: integer` | Confirm a previously claimed task. Does not claim it again. |
| `agent.result` | `attempt_id: UUID`, `output: object`, `evidence: Evidence[]`, `context_revision: integer` | Validate against the task output schema and current fence before committing. |
| `context.update` | `base_revision: integer`, `namespace: string`, `patch: object` | Stage a scoped merge with explicit version precondition. |
| `verification.request` | `finding_refs: string[]`, `snapshot_id: string` | Assign evidence checks to an eligible separate verifier. |
| `verification.result` | `verified: string[]`, `rejected: object[]`, `snapshot_id: string` | Partition all requested findings and explain every rejection. |
| `agent.failure` | `attempt_id: UUID`, `code: string`, `detail: string` | Sanitize detail. Scheduler determines retryability from the error class. |
| `cancellation` | `scope: workflow or task`, `reason: string` | Engine propagates an authorized shutdown. An agent cannot unilaterally cancel another workflow. |

Use the [demo evidence schema](DEMO_WORKFLOW.md). A verification message is a typed exchange within an assigned task. Only the associated guarded task outcome settles the attempt.

### Example exchange

A planner delegates the inventory step. IDs and timestamps are illustrative.

```json
{
  "message_id": "00000000-0000-4000-8000-000000000001",
  "workflow_id": "00000000-0000-4000-8000-000000000010",
  "task_id": "00000000-0000-4000-8000-000000000020",
  "sender_agent_id": "00000000-0000-4000-8000-000000000030",
  "recipient_agent_id": "00000000-0000-4000-8000-000000000040",
  "message_type": "task.delegate",
  "correlation_id": "00000000-0000-4000-8000-000000000050",
  "causation_id": null,
  "protocol_version": "1.0",
  "created_at": "2026-12-30T09:00:00Z",
  "deadline": "2026-12-30T09:05:00Z",
  "payload": {
    "capability": "repository.inventory",
    "depth": 1,
    "input_ref": "context/snapshot"
  }
}
```

The assigned agent replies after a worker has successfully claimed the task.

```json
{
  "message_id": "00000000-0000-4000-8000-000000000002",
  "workflow_id": "00000000-0000-4000-8000-000000000010",
  "task_id": "00000000-0000-4000-8000-000000000020",
  "sender_agent_id": "00000000-0000-4000-8000-000000000040",
  "recipient_agent_id": "00000000-0000-4000-8000-000000000030",
  "message_type": "task.accept",
  "correlation_id": "00000000-0000-4000-8000-000000000050",
  "causation_id": "00000000-0000-4000-8000-000000000001",
  "protocol_version": "1.0",
  "created_at": "2026-12-30T09:00:03Z",
  "deadline": "2026-12-30T09:05:00Z",
  "payload": {
    "attempt_id": "00000000-0000-4000-8000-000000000060",
    "context_revision": 2
  }
}
```

### Admission and concurrency

1. Enforce a 64 KiB encoded message limit, JSON object depth at most eight, strict field types and known fields only. Validate UUIDs, timestamps, payload bounds, task schema and capability versions. Never deserialize executable objects. Treat model and repository text as data.
2. Authenticate before lookup. Reject foreign workflow, sender spoofing, bad causal ancestry, disallowed sender–recipient edges, mismatched attempt, expired grant and unauthorized tools. Pin agent versions at admission. Select enabled eligible agents by exact capability set then stable ID.
3. Deduplicate by message ID and canonical envelope digest inside the outcome transaction. Same ID and digest returns the prior receipt without spending more budget. Changed content conflicts. Reject causal cycles and repeated equivalent proposals without new inputs.
4. Read a filtered snapshot with `context_revision`. Each task owns `tasks/<task_id>`, while the engine owns immutable inputs, budgets, policy and verified evidence. Stage only allowed structured keys, never arbitrary paths. Apply a patch with compare-and-swap at successful commit. On conflict re-read, validate and rebase disjoint writes within remaining iterations. Reject overlapping stale writes. Failed attempts cannot publish partial context. Persist accepted messages, new revision and event atomically.
5. A task result can propose work only through the [scheduler](ARCHITECTURE.md). A reply cannot recursively invoke an agent. Terminate on a final result, denied proposal, cancellation, timeout, exhausted allowance or repeated plan without progress.

### Server ceilings

| Limit | Proposed local default and enforcement |
| --- | --- |
| Delegation depth | 3 edges from a root at depth 0. Count agent delegation ancestry separately from DAG dependency length. |
| Generated work | At most 16 newly admitted tasks cumulatively and 32 total nodes including initial tasks. Retries never mint new logical tasks. |
| Execution duration | 600 s from queue admission, including waiting and retries. A child cannot extend this clock. |
| Agent iterations | 4 planning or reasoning turns per logical task across all attempts. Each model-driven turn consumes one before invocation. Transport acknowledgements consume none. |
| Total tokens | 16,384 input plus output tokens across all agents, retries and fallback calls. Reserve before invocation under the workflow lock using the [inference policy](INFERENCE.md). |

Owners can lower these ceilings. Persist cumulative counters across crashes. Reserve expansion and turn capacity before accepting work. If any check fails, reject the full proposal, emit a reason and apply the [failure policy](WORKFLOW_LIFECYCLE.md).
