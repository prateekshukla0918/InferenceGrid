# Agent protocol v1

Proposed internal JSON protocol. Role agents collaborate through the engine under their owner's workflow policy. Agents are registered definitions executed by workers. A message is a request for the engine to validate, never a grant of authority. Redis task deliveries carry references separately.

## Envelope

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

## Types and minimum payloads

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

## Example exchange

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

## Admission and concurrency

1. Enforce a 64 KiB encoded message limit, JSON object depth at most eight, strict field types and known fields only. Validate UUIDs, timestamps, payload bounds, task schema and capability versions. Never deserialize executable objects. Treat model and repository text as data.
2. Authenticate before lookup. Reject foreign workflow, sender spoofing, bad causal ancestry, disallowed sender–recipient edges, mismatched attempt, expired grant and unauthorized tools. Pin agent versions at admission. Select enabled eligible agents by exact capability set then stable ID.
3. Deduplicate by message ID and canonical envelope digest inside the outcome transaction. Same ID and digest returns the prior receipt without spending more budget. Changed content conflicts. Reject causal cycles and repeated equivalent proposals without new inputs.
4. Read a filtered snapshot with `context_revision`. Each task owns `tasks/<task_id>`, while the engine owns immutable inputs, budgets, policy and verified evidence. Stage only allowed structured keys, never arbitrary paths. Apply a patch with compare-and-swap at successful commit. On conflict re-read, validate and rebase disjoint writes within remaining iterations. Reject overlapping stale writes. Failed attempts cannot publish partial context. Persist accepted messages, new revision and event atomically.
5. A task result can propose work only through the [scheduler](ARCHITECTURE.md). A reply cannot recursively invoke an agent. Terminate on a final result, denied proposal, cancellation, timeout, exhausted allowance or repeated plan without progress.

## Server ceilings

| Limit | Proposed local default and enforcement |
| --- | --- |
| Delegation depth | 3 edges from a root at depth 0. Count agent delegation ancestry separately from DAG dependency length. |
| Generated work | At most 16 newly admitted tasks cumulatively and 32 total nodes including initial tasks. Retries never mint new logical tasks. |
| Execution duration | 600 s from queue admission, including waiting and retries. A child cannot extend this clock. |
| Agent iterations | 4 planning or reasoning turns per logical task across all attempts. Each model-driven turn consumes one before invocation. Transport acknowledgements consume none. |
| Total tokens | 16,384 input plus output tokens across all agents, retries and fallback calls. Reserve before invocation under the workflow lock using the [inference policy](INFERENCE.md). |

Owners can lower these ceilings. Persist cumulative counters across crashes. Reserve expansion and turn capacity before accepting work. If any check fails, reject the full proposal, emit a reason and apply the [failure policy](WORKFLOW_LIFECYCLE.md).
