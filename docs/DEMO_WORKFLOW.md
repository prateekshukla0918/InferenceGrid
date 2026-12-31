# Autonomous Repository Intelligence

## Phase 6 · Restart during a live attempt

With the [test PostgreSQL and Redis services](../README.md) running and the test database migrated, run the following from the project root.

```sh
IG_ENV=test uv run --locked python -m apps.demos.restart
```

This opt-in check uses a fresh pool, a loopback API subprocess, an independent worker and the deterministic six-task review. It pauses the worker after its second claim while heartbeats continue. The harness kills only its own API child, starts a new API on the same port and waits for the same attempt to renew before releasing the worker. It checks the original planner result, winning attempt IDs, message count and final context revision. Synthetic rows remain in the test database.

On 31 December 2026 the first API had one completed planner, one active analysis, two ready analyses and two pending tasks. The replacement observed one live attempt and one prior success. The worker renewed before the original lease expired. The planner and active attempt both retained their original IDs. The review completed with six attempts, six distinct winners, six context revisions and 26 protocol messages.

| Observation | Elapsed time |
| --- | ---: |
| Restoring the workflow inside the startup transaction | 4.954 ms |
| API kill to first successful readiness response | 477.834 ms |
| API kill to observing the same lease renewed | 526.308 ms |
| API kill to observing completion | 1,277.012 ms |

The first value measures checkpoint reconciliation inside PostgreSQL-backed application code. The other values include process startup and polling. The raw observation in `docs/measurements/phase6.json` used a 200 ms heartbeat, seven-second stale threshold and nine-second lease. This single controlled interruption does not establish a recovery SLA. The [lifecycle](WORKFLOW_LIFECYCLE.md) describes longer outages and lease loss.

## Phase 4 · Real worker demonstrations

After the [native setup](../README.md), start the private PostgreSQL cluster and test Redis, then run the following. No separate API process is required. The harness creates a fresh stream namespace and loopback listener per case. It uses synthetic test accounts, leaves database history intact and terminates only its own workers.

```sh
sh scripts/postgres.sh status || sh scripts/postgres.sh start
IG_ENV=test sh scripts/redis.sh start
IG_ENV=test uv run --locked alembic upgrade head
IG_ENV=test uv run --locked python -m apps.demos.demo
IG_ENV=test uv run --locked pytest -q tests/integration/test_processes.py
```

The workers execute the same planner, three analysis branches, mandatory verification join and synthesis as the local fixture. The harness checks six unique winners, edge ordering, six context revisions, two verified findings and empty pending and backlog counts on success. Test-only barriers report entry into specific worker stages. SIGUSR1 releases a barrier. SIGKILL and SIGTERM exercise different shutdown paths.

| Case | Observed outcome on 30 December 2026 |
| --- | --- |
| A · Normal | `d43e9a04-249e-4c14-90ac-bfcd6efa9347` completed with two distinct workers on independent analysis branches and six winners. |
| B · Termination | `4ceadfcc-f957-4b4a-bdee-be2c70b74cb0` lost a running planner. Its worker became STALE. The replacement claimed generation two 2,103.292 ms after termination, 104.658 ms after expiry. Seven attempts produced six winners. |
| C · Duplicate | `d46a8c59-a50a-4618-aba3-b809d9d45d15` received the same dispatch under a second Redis ID. PostgreSQL recorded one duplicate, six READY events and six winners. |
| D · Broker and publisher failure | `10f639a4-274a-4a91-a93a-016d5738a434` retained a READY outbox row through one failed connection to an absent private socket. The relay switched back to live Redis, published and deliberately skipped confirmation. Expiring only that reservation triggered a third offer. One duplicate was discarded. Six winners committed. |
| E · Cancellation | `3241a389-e2bd-49ca-8645-1d6593233382` preserved the committed planner and cancelled one executing analysis, two READY siblings and two dependent tasks. Only two attempts existed. No further context or winner was accepted. |
| Graceful drain | `8d154ad3-a4f6-4cba-bed1-918b2e884f0e` drained one planner to OFFLINE and another worker completed the graph with three generated branches. |

The process tests also kill a reader before claim and a worker after commit but before ACK. Reclamation leaves six total attempts in both cases. Separate transactional tests submit stale completions, recheck shared context and exhaust the replacement allowance. The outage case isolates the publisher connection and uses a confirmation hook. It does not stop another application's Redis or simulate a host power failure.

## Phase 3 flagship demonstration

After completing the [local setup](../README.md), run the following from the repository root. No HTTP server is needed for these four scenarios.

```sh
sh scripts/postgres.sh status || sh scripts/postgres.sh start
uv sync --locked
IG_ENV=test uv run --locked alembic upgrade head
IG_ENV=test uv run --locked python -m inferencegrid.orchestration.demo
```

The command requires the isolated test profile and emits four JSON records. Each scenario creates a fresh synthetic account, four pinned agent definitions and a workflow. Data remains available in the test database. Only the two bundled files may be read. The agents use deterministic rules and never run instructions from the files.

```mermaid
flowchart LR
    P[Planner] --> A[Architecture]
    P --> D[Dependencies]
    P --> F[Performance]
    A --> V[Evidence verification]
    D --> V
    F --> V
    V --> S[Synthesis]
```

The planner releases three independent tasks in one commit. The demonstration places a three-party barrier at the invocation boundary. Each branch must hold a slot before any proceeds. PostgreSQL parent finish times and child claim times independently verify the join in the tests. Only the scenario hooks introduce a controlled fault or wait. The graph, claims and outcomes go through the ordinary execution services.

### Observed runs

| Scenario and local workflow | Disposition | Durable records |
| --- | --- | --- |
| Success `99ddb6c6-e2c1-4757-94eb-59559b6775cb` | COMPLETED, all six succeeded | 7 edges, 6 attempts, 26 messages, 49 events, revision 6 |
| Failure `bdebc2e5-8fd8-4c29-ad5e-ffd636ab631d` | FAILED, dependencies branch failed, architecture and performance succeeded, verification and synthesis skipped | 4 attempts, 15 messages, 34 events, revision 3 |
| Cancellation `19aaf233-3f02-42e9-a1ba-cd8105e3951e` | CANCELLED after the three branches entered, plan retained and five nodes cancelled | 4 attempts, 10 messages, 30 events, revision 1 |
| Expansion `59a516cb-5246-454c-bfd6-67177bab0739` | COMPLETED after the planner added three approved analysis nodes and connected the waiting join | 8 edges, 6 attempts, 26 messages, 50 events, revision 6 |

The report verified `component = ledger-reader` at `service.ini:2` and `postgresql==17` at `dependencies.txt:1`. “The fixture establishes a performance guarantee.” remained unresolved. No measured performance evidence exists in the fixture. The complete and expanded runs both returned `deterministic-rules`. Workflow, attempt and finding IDs change with each run.

For an end-to-end HTTP check, start `IG_ENV=test uv run --locked python -m apps.api.main` and run `uv run --locked python scripts/dag_smoke.py` in a second terminal. It creates two accounts, registers owner agents, validates, queues, replays the start, polls completion and checks all attempts, event history and foreign denials. The [benchmark](BENCHMARKS.md) uses the same six-node static graph without a barrier so a single slot can complete it.

## Original Phase 2 review

Run from the repository root with Python 3.12, uv and native PostgreSQL 17. The [initial setup](../README.md) creates the private cluster and test settings. This is the small, single-process path for the 8 GB Apple M3. It needs no API server, Redis, container VM, GPU or model service.

```sh
export PATH="$(brew --prefix postgresql@17)/bin:$PATH"
uv sync --locked
sh scripts/postgres.sh status || sh scripts/postgres.sh start
IG_ENV=test uv run --locked alembic upgrade head
IG_ENV=test uv run --locked python -m inferencegrid.agents.demo
```

The command uses the development or test profile and refuses production. Every run creates a synthetic account with an undisclosed random password, four reserved definitions, one test-mode draft and its history. These records remain in PostgreSQL. A fresh database session reads the committed data before the command prints JSON. UUIDs and times vary. The fixture observations and decision rules are deterministic.

1. The planner receives a review request containing the hypothesis “The service runs in two regions.” The registry resolves the three requested roles using the approved membership and tool requirements.
2. The analyst uses `fixture.read` on `packages/inferencegrid/agents/fixture`. Exact matches in two small files produce observations. Comments and URLs have no operational meaning. The supplied hypothesis travels as an unverified finding.
3. The verifier loads the analysis by interaction UUID and independently opens the pinned files. It checks workflow and snapshot identity, file SHA-256, relative filename, one-based line span, excerpt SHA-256, exact observation and the meaning of the declaration. A mismatched reference or claim is rejected. An absent reference is insufficient. A declaration cannot establish a running deployment.
4. Synthesis matches finding UUIDs to verdicts and retains every unresolved finding separately. The coordinator validates the report and commits the exchange. It uses fixed calls in one process, with no graph traversal or language model.

The command sends JSON logs to standard error and the report to standard output. With the default INFO level, redirect them separately using `IG_ENV=test uv run --locked python -m inferencegrid.agents.demo > .local/phase2-demo.json 2> .local/phase2-interactions.jsonl` after local setup. Four selection records, 17 delivery records and four interaction summaries share a correlation UUID. The bus checks the submitted verdicts against the pinned source again before accepting them.

### Observed local result

Workflow `a2075aad-aeb3-4b92-b294-eef876a39a56` remained `CREATED`. The mode was `deterministic-rules`. Its pinned snapshot was `4b645316218883b84525ca9adb0bb182a7e457bca0ce654cdcf0c03d78f0cc0e`.

| Claim | Evidence | Decision |
| --- | --- | --- |
| Declared component is ledger-reader. | `service.ini:2` contains `component = ledger-reader` | Verified |
| Declared PostgreSQL version is 17. | `dependencies.txt:1` contains `postgresql==17` | Verified |
| The service runs in two regions. | No source reference | Insufficient, retained under `unresolved` |

A second process retrieved the same report, 17 receipts at sequences 2–18 and context revisions 1 (planner), 2 (analysis), 3 (verifier) and 4 (synthesis). Sequence 1 records draft creation. The exchange has one discovery, three delegations, three acceptances, four context updates, four results and one verification request and response. To repeat the restart check with a fresh owner, run `IG_ENV=test uv run --locked pytest -q tests/integration/test_collaboration.py -k persisted_demo`. Authenticated owners can inspect their own workflows with the [history and context API](API.md). The command creates no browser session.

## Planned full demonstration

The sections below describe a future review of an authorized repository snapshot, parallel analysis and recovery. Those execution paths are outside the Phase 2 example.

## Input and graph

An owner chooses a pre-provisioned read-only snapshot, an analysis goal, an explicit provider mode and limits no higher than the [protocol ceilings](AGENT_PROTOCOL.md). The server resolves the pinned revision and digest, applies [repository intake controls](SECURITY.md) and binds the eight role definitions. Default to `fail_fast`. A fixture run demonstrates coordination and must be labeled as such.

```mermaid
flowchart TD
    P[Planner] --> R[Repository Analysis]
    R --> A[Architecture]
    R --> D[Dependency]
    R --> F[Performance Analysis]
    R --> S[Security Analysis]
    A --> V[Evidence Verification]
    D --> V
    F --> V
    S --> V
    V --> Y[Synthesis]
```

The MVP can submit the complete eight-node template. A bounded expansion variant starts with the planner, which proposes the other seven nodes as one approved patch. Both produce the same graph. The four analyses can proceed concurrently after inventory, subject to worker slots. One local model slot can serialize generation while independent file reads overlap. Verification waits for all four successes. Synthesis reads only the verified bundle and approved coverage metadata.

## Shared schemas

All objects are versioned, size-limited and validated. IDs are scoped to the run. Use repository-relative paths normalized by the file service. The snapshot ID resolves to a pinned revision and content digest without revealing host paths.

| Type | Required fields |
| --- | --- |
| `Request` | `snapshot_id: string, goal: string, provider_mode: test or ollama, limits: object` |
| `Plan` | `snapshot_id: string, paths: string[], roles: string[], edges: Edge[], exclusions: string[]`. Edges use the [API graph contract](API.md). |
| `Inventory` | `snapshot_id: string, files: FileRef[], manifests: string[], modules: string[], exclusions: string[]` |
| `FileRef` | `path: string, digest: string, language: string, lines: integer` |
| `Evidence` | `snapshot_id: string, path: string, file_digest: string, start_line: integer, end_line: integer, excerpt_digest: string, observation: string` |
| `Finding` | `id: string, category: string, claim: string, confidence: low/medium/high, evidence: Evidence[], limitations: string[], recommendation: string` |
| `Analysis` | `category: string, findings: Finding[], coverage: string[], unknowns: string[]`. Empty findings are allowed. |
| `VerifiedBundle` | `snapshot_id: string, verified: Finding[], rejected: [{id, reason}], coverage: string[], unknowns: string[]` |
| `Report` | `snapshot_id: string, revision: string, provider_mode: string, summary: string, sections: object, evidence_index: object, limitations: string[], provenance: object` |

## Role contracts

| Agent | Depends on | Input → output | Capability, scoped tools and responsibility |
| --- | --- | --- | --- |
| Planner Agent | None | `Request → Plan` | `workflow.plan`, capability lookup and template validator. Choose authorized paths and assignments within budget. |
| Repository Analysis Agent | Planner | `{snapshot_id, paths} → Inventory` | `repository.inventory`, bounded tree listing and text metadata reader. Classify modules, manifests and exclusions. |
| Architecture Agent | Repository Analysis | `Inventory → Analysis` | `analysis.architecture`, static import reader and scoped excerpts. Map components and observed dependencies. |
| Dependency Agent | Repository Analysis | `Inventory → Analysis` | `analysis.dependencies`, data-only manifest and lockfile readers. Identify declared and resolved versions, noting uncertainty. Never install dependencies. |
| Performance Analysis Agent | Repository Analysis | `Inventory → Analysis` | `analysis.performance`, bounded static syntax reader. Identify possible expensive patterns as hypotheses. Never infer measured latency. |
| Security Analysis Agent | Repository Analysis | `Inventory → Analysis` | `analysis.security`, read-only policy and configuration checklist. Report evidence of configured controls and coverage gaps without executing probes or exposing secrets. |
| Evidence Verification Agent | All four analyses | `{inventory: Inventory, analyses: Analysis[4]} → VerifiedBundle` | `evidence.verify`, independent digest, line-range and claim checks. Accept, reject or mark unsupported. |
| Synthesis Agent | Evidence Verification | `VerifiedBundle → Report` | `report.compose`, constrained report renderer and reference validator. Preserve uncertainty and cite only accepted IDs. |

Agents read immutable inputs and role-filtered projections of upstream committed outputs. Each writes only its own task namespace through context revision checks. The engine owns snapshot identity, graph, counters and the accepted evidence index. Neither an analysis agent nor the synthesizer can approve its own evidence.

## Evidence and report acceptance

1. For each claim require at least one permitted source span, a nonempty observation and an existing file in the same snapshot. Use one-based inclusive line numbers. Compute digests over pinned bytes and an explicitly defined UTF-8 excerpt with LF-normalized line endings. Reject missing, altered, excluded or out-of-range sources.
2. Re-read evidence independently. Verify that the cited text supports the specific claim. Distinguish observed declarations from runtime behavior. A matching digest alone does not prove the interpretation. Reject unsupported generalizations and record uncertainty for human review.
3. Require the verified and rejected ID sets to be disjoint and exhaustive. Refuse duplicate finding IDs. A successful verifier can reject individual claims. If verification itself fails, do not publish a report. An empty verified set yields a coverage-only report with explicit limitations.
4. The report contains snapshot and revision, mode and adapter provenance, executive summary, component map, dependency inventory, performance hypotheses, security-control observations, prioritized recommendations, evidence index by finding ID, exclusions and unresolved questions. Every factual summary sentence and recommendation must reference verified IDs or explicit inventory metadata. Revalidate links, redact excerpts and reject any new unsupported claim before committing COMPLETED.

## Future demonstrations

| Scenario | Controlled setup and action | Expected evidence and pass condition | Status |
| --- | --- | --- | --- |
| End-to-end success | Pin a small fixture with known spans and an unsupported candidate. Run all eight roles. Repeat separately with a real local model. | Timeline shows four independent analyses and one join. Only supported claims reach the report. Verify all cited spans and the actual adapter label. | Pending |
| Worker terminates mid-task | In an isolated test, stop the worker after an analysis claim and before outcome commit. Start a replacement. | Observe expired lease, LOST attempt, RETRY_WAIT, new generation, one winning result and no double release of the join. Reject a late old result. | Pending |
| Model fails | Configure two compatible local revisions and make the preferred adapter temporarily unavailable after selection. Repeat with insufficient remaining tokens. | First request and charge are visible. At most one fallback succeeds within budget, or a typed denial ends the attempt. Never switch silently to fixtures or cloud. Scripted failures verify policy separately. | Pending |

A two-model local demonstration depends on measured memory headroom. Load models sequentially or record the case as pending when the laptop cannot accommodate it.
