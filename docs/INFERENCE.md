# Inference strategy

## Phase 2 boundary

`inferencegrid.inference.provider` defines a provider with advertised capabilities and an async `generate` method. `infer` checks capability support, applies the request timeout (up to 30 seconds), validates the response and reports `UNSUPPORTED_CAPABILITY`, `PROVIDER_TIMEOUT` or `PROVIDER_FAILURE` without including the input or adapter exception. The only adapter echoes up to 4,096 characters for `fixture.echo` and labels its response `deterministic-test`.

The four-agent example uses deterministic file rules directly. It makes zero model calls and its report says `deterministic-rules`. The test adapter and the example require no paid key, model download or GPU.

## Proposed Phase 5 baseline

The remaining sections describe future provider integration, routing and measurement.

## Modes and adapter contract

| Mode | Execution | Provenance and limits |
| --- | --- | --- |
| `test` | Deterministic fixture lookup or scripted error, no model loaded | Return `adapter_kind=test`, fixture revision and simulated usage. Label reports and traces as fixtures. Exclude from real model latency, cost and quality data. |
| `ollama` | Actual request to an approved loopback model server with a pinned local artifact | Record adapter, resolved model revision, usage source and cache disposition. A missing server or artifact yields an explicit unavailable error. |
| Remote, deferred | Optional provider using operator-managed credentials | Requires an approved adapter, outbound policy, explicit owner consent, cost limits and data review. Never implicit on local failure. |

The worker-side adapter executes a policy decision validated by the control API. The provider-neutral interface is asynchronous. The following names describe contracts, not installed functions.

| Operation | Input | Output and obligation |
| --- | --- | --- |
| `describe` | Approved catalog reference | Immutable model identity, version and supported features. Never download a model on demand from user input. |
| `health` | Model reference and probe deadline | Status, observation time and sanitized reason. Keep probes cheap and bounded. |
| `estimate` | Canonical rendered prompt, tokenizer identity, schema and options | Conservative input bound, maximum output and method. Include chat templates, tool descriptions and hidden overhead. |
| `generate` | Authorized request, model revision, generation limits, absolute deadline and cancellation signal | Typed response, finish reason, normalized usage, usage source and measured timing, or classified error. |
| `generate_batch` | Optional list of compatible independently identified requests | Exactly one isolated outcome per item. Unsupported by default. |

A request includes workflow, task, attempt and logical call IDs, capabilities, validated messages, output schema, sampling settings, data policy, maximum output and deadline. The adapter receives only needed content and an opaque correlation ID. The control API receives policy fields, digests and bounds. A response identifies the model, revision, adapter kind, real versus simulated usage, cache status, latency and validated output. Persist metadata in [inference_requests](DATABASE.md). Keep raw contents outside telemetry.

For Ollama start with a single non-streaming [chat request](https://docs.ollama.com/api/chat) to a configured local model. Check the actual revision, completion status and output schema. Read `prompt_eval_count` and `eval_count` when present. Missing counts require conservative settlement. Do not confuse a returned JSON string with a verified finding.

## Catalog and selection

Record provider, artifact revision, approved adapter reference, context and output limits, supported input modalities, structured-output/schema features, tools, languages, tokenizer or estimator, sampling constraints, privacy class, native batching flag, priority and enabled state. Track health as unknown, healthy, degraded or unavailable with observation time, recent error class and cooldown. An unknown or stale model requires a bounded probe before selection. Health is a hint, never a success guarantee.

1. Validate the live assignment, owner policy, explicit mode and remaining time. Exclude disabled, stale-unverified, unhealthy, unauthorized or already tried revisions.
2. Require exact capability compatibility, enough context for input plus bounded output, allowed data locality and an enforceable token bound. Reject when none qualify. Pin the resolved revision.
3. Sort by configured priority descending, then stable model ID ascending. Look for a permitted cache entry using that revision. Otherwise obtain a provider slot and reserve budget before invocation. Keep only one active local generation across workers by serializing admission with a transaction-scoped PostgreSQL advisory lock for the local backend, acquired after the workflow lock. Check reserved and uncertain calls across workflows under this lock. A reconciled uncertain call can move to failed with the conservative charge preserved once the backend confirms it has stopped.
4. On a temporary health or transport failure, account for the first call and re-evaluate once for a different eligible model in the same mode. Use a fresh reservation and increment `try_no` under the same `call_id`. A cancelled, forbidden, invalid or over-budget request cannot fall back. If no replacement exists, return a typed failure to the [task retry policy](WORKFLOW_LIFECYCLE.md).
5. After obtaining real measurements, evaluate rankings based on observed queue plus generation latency, quality thresholds, memory residency and estimated monetary cost. Track currency and pricing version for any future remote adapter. Do not assume the cheapest or fastest candidate meets a task's accuracy requirement.

## Admission and accounting

The default allowance is 16,384 aggregate input and output tokens per workflow. A task iteration can trigger a logical model call. Provider fallback still consumes additional tokens. A fixture uses simulated charges to exercise the same limits in a separate series.

- Prefer an exact tokenizer for the pinned model and rendering template. Otherwise require a validated upper bound including template overhead and a hard provider output cap. A rough character estimate alone cannot enforce a hard limit. Reject calls without a reliable bound. Ensure the total fits the model context and the requested output fits its limit.
- Under a short workflow lock verify the current attempt, deadline, cancellation status and unique `(attempt_id,call_id,try_no)`. Admit only if `tokens_used + tokens_reserved + input_bound + max_output ≤ token_budget`. Insert the reservation and increment the workflow reserved count together. Release locks before network I/O.
- On success move actual usage from reserved to used and free surplus once. Release the full reservation on proven pre-send failure. Charge the entire reservation on unknown usage, worker loss or ambiguous timeout. Mark conservative charges explicitly. A repeated settlement cannot spend or refund twice. A provider exceeding the promised bound is a policy fault. Block further work, preserve the anomaly and quarantine the adapter.
- Example accounting only — with 1,000 tokens left, a 600-token input bound and 300-token output cap reserve 900. A concurrent request needing 200 must wait or fail. If usage settles at 700, the remaining allowance becomes 300. If usage is unknown, only 100 remains.
- Use a proposed 30 s provider timeout capped by the remaining attempt and workflow deadlines. Abort on cancellation. Distinguish invalid request, permission denied, timeout, rate limited, unavailable, malformed response and internal error. Respect retry hints, bound probe frequency and avoid a second retry loop inside adapters. Keep an uncertain in-flight local call's slot quarantined until the backend confirms completion or a safe reset.

## Cache policy

Default to bypass. Permit explicit reuse for stable, non-sensitive, side-effect-free inputs with a deterministic policy and no mutable tool reads. A low temperature alone does not establish reproducibility. Bypass secrets, private repository excerpts, changing context, non-repeatable sampling, errors, streamed partials and any request whose policy forbids storage.

Partition Redis keys by owner and mode. Digest canonical messages, system prompt and template versions, snapshot and context revision, model artifact, adapter revision, decoding options, seed, tool schemas, output schema and policy version. Recheck authorization and schema on every hit. Keep a bounded TTL of at most 15 minutes and evict on policy revocation, deletion, artifact change or data removal. Version changes produce misses even if eviction is delayed. Record source metadata and zero new provider tokens for hits. Keep task, iteration and time limits in force. Treat a cache outage as a miss subject to normal admission.

## Batching boundary

The MVP sends independent calls. Queuing concurrent single requests and concatenating prompts do not constitute safe batching. Only enable a future adapter's explicit native batching operation if it preserves item isolation, maps outputs and usage back to each request and supports per-item deadlines, failure handling and cancellation. Require matching provider, model revision, owner/security scope, modality, schema, decoding and tool constraints, compatible lengths and memory bounds, plus a wait window shorter than the earliest deadline. Reserve budget for each item separately. Fall back to independent calls before dispatch when any guarantee is absent.

## Acceptance probes

Use scripted adapters to test deterministic ordering, unsupported features, two simultaneous reservations, idempotent settlement, expired deadlines, changed cache keys, ambiguous usage, denied remote routing and the single-fallback limit. Separately run a small pinned local model and record actual provenance. A skipped local test leaves genuine inference unverified.
