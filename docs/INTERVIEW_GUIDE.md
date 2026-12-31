# Interview guide

## Portfolio summary

Built a Python and React orchestration platform that schedules multi-agent graphs across Redis workers, routes local inference under token budgets and traces each accepted result back to a versioned workflow and its evidence.

### Three résumé bullets

- Implemented a DAG scheduler and four-role collaboration engine with typed messages, bounded expansion, priority dispatch and independently verified fixture reports.
- Built a PostgreSQL transactional outbox and Redis Streams worker pool with renewable leases, generation fencing and checkpoint recovery. Verified a six-task review across an API restart while retaining the accepted planner result.
- Reduced median completion time from 782 ms to 483 ms with owner-scoped inference caching in three warm, paired six-task reviews using two workers and local Qwen2.5 0.5B on an Apple M3.

### Three-minute walkthrough

1. **0–30 seconds** — Start with the [local Ollama setup](../README.md) already running. Open the repository template. Show the planner, three parallel analyses, verifier and synthesis join. Explain how the scheduler detects cycles before dispatch.
2. **30–75 seconds** — Choose Ollama, validate, save and run. Select an analysis node. Explain why a worker must present the current lease and generation. Use the timeline to replay short-lived steps.
3. **75–120 seconds** — Show the model revision, token count and cache status. Open the report and expand the source line for PostgreSQL 17. Explain why the performance hypothesis remains unresolved.
4. **120–155 seconds** — Run the same template again under the same account within the cache window. Show which calls actually hit. Use the [measured pairs](BENCHMARKS.md) for the performance claim.
5. **155–180 seconds** — Explain the [restart drill](DEMO_WORKFLOW.md). Distinguish repeatable computation from a single accepted database result. Finish with the single-controller trade-off and the missing public-host validation.

### Release and security questions

**Why a single host?** The API owns graph admission, model concurrency and recovery. A local socket keeps Redis private, workers receive no PostgreSQL login, and nginx terminates HTTPS and forwards socket upgrades. A host outage affects everything. Horizontal control-plane scaling would require coordinated admission, session limits and recovery.

**What did the release rehearsal prove?** A local TLS proxy served the built dashboard. Two workers completed a real model run. After an API restart, a new login retrieved the same report. A separate database restore preserved its ID, counters and verdict totals. Linux service startup and public operations remain host-specific checks in the [runbook](../infra/README.md).

## Phase 7 implementation questions

**How does the dashboard recover from a missed update?** A workflow sequence orders committed events. The client resumes from the last contiguous entry, skips duplicates and fills gaps from the same history over REST. The timeline describes what happened. The graph, results and charges come from refreshed authorized projections.

**Where is access enforced?** The API checks cookie, Origin and workflow ownership before a stream opens and rechecks the session and owner on each page. Writes carry CSRF tokens. Worker details and cross-workflow model statistics require the operator role. A stale draft revision fails before it can overwrite another edit.

**Can a successful model call verify a claim?** No. The report groups findings by the server's independent evidence decisions. The local walkthrough verified the two file declarations and left the performance hypothesis and the model's suggestion unresolved.

## Phase 6 implementation questions

**What is the checkpoint?** Each commit already records the graph, successful parents, result winners, context, attempts, token ledger and dispatch intent. Rebuild derived counts under the workflow lock. A second serialized graph would require its own consistency rules.

**What if the API dies while a worker is running?** The worker may outlive the controller. Honor its lease and permit renewal by the same live session. A replacement receives a new generation only after the old attempt has closed. In the [restart demonstration](DEMO_WORKFLOW.md), the original attempt renewed and won.

**Why persist a retry timestamp?** An in-memory timer disappears during restart. Persist the sampled backoff with the failure. A due check under the same workflow lock creates the next READY generation once. The task stays unfinished and blocks its joins during the wait.

**Why can a failed inference consume tokens?** The model may have generated a response before the connection failed. Unknown usage consumes the full reservation once. Each new call must qualify against the remaining allowance. External effects need independent idempotency.

**Can an operator reopen a failed workflow?** Terminal states are immutable. After transient retry exhaustion, an authenticated owner can request a new draft and explicitly start it. The old evidence and charges remain available for inspection.

## Phase 5 implementation questions

**What does the model decide?** It extracts a component and dependency version and proposes a way to measure performance. Even a schema-valid extraction can be wrong. The host binds the actual file lines and the verifier recomputes their meaning. The performance hypothesis and measurement suggestion remain unresolved.

**How is a model chosen?** Check the configured provider, installed digest, capability, context and memory. Rank survivors using configured latency and cost, with the tag as a stable tie-breaker. Persist each candidate's reason. A transient failure permits one other eligible revision in the same mode if the deadline and budget allow.

**What if the lease expires during generation?** PostgreSQL reserves a bounded amount under the workflow lock. Generation runs outside the transaction. Settlement rechecks worker, attempt, generation and lease. Revocation charges an ambiguous call once. A late result cannot populate the cache or change the accepted context. A current completion must match the digest of the validated result.

**What does a hit save?** The cache stores validated model output under the owner and a digest of the exact request and configuration. Reusing that output still requires authorization, new citations and evidence checks. The [three measured pairs](BENCHMARKS.md) saved 149 reported tokens per repeat. A larger prompt, another owner or a new model revision can change the result.

**Why serialize requests?** One generation slot shared by the API bounds memory pressure from independent workers. The chosen generation endpoint gives us one result and one usage record per call. Native batching is deferred until individual outputs, charges and cancellation can be kept separate.

## Phase 4 implementation questions

**Why add a broker if PostgreSQL owns the graph?** The scheduler produces ready task references. Redis wakes competing consumers with free slots. PostgreSQL checks whether each delivery can become an attempt. Rebuilding broker entries does not require inventing workflow state.

**Why a stream over Pub/Sub or a list?** Pub/Sub has no history for an offline consumer. A destructive list pop can lose unfinished work. A stream group remembers deliveries in a pending list until ACK. XAUTOCLAIM lets another reader inspect abandoned entries without deciding whether it may run them.

**What can go wrong with a dual write?** Publishing first can expose a rolled-back task. Committing first can strand it on a crash. The outbox commits intent with readiness. The relay can retry publication, including after a successful XADD whose confirmation was lost. A due scan also catches a lost confirmed message. This gives at-least-once behavior within the workflow lifetime.

**Why is an ACK insufficient for exactly-once execution?** A server can commit then lose its reply. A worker can exit before ACK. Another worker can receive the same logical dispatch under a new ID. Workflow locks, unique generation and winner constraints and an atomic context transaction protect accepted state. External side effects would require their own idempotency and compensation.

**What if a paused process resumes?** A heartbeat indicates recent contact. A lease conveys time-limited authority for one attempt. Missing a heartbeat does not immediately authorize another attempt. After lease expiry an eligible task advances its generation. The old process cannot renew, write a patch, release a child or replace a winner. The [termination demo](DEMO_WORKFLOW.md) exercises this boundary.

**Where does backpressure act?** The producer considers worker slots, per-run limits, global capacity, outstanding offers and stream depth. Workers read one item per free slot. PostgreSQL checks capacity again on claim. A large pending count can indicate slow processing or an ACK delay. Queue wait, occupied slot time and CPU usage measure different things.

**Why did two workers deliver a modest gain?** Planner, verifier and synthesis are serial. Only three analyses overlap. The control plane still serializes short transactions. [Measured results](BENCHMARKS.md) show lower queue wait and utilization with additional resident memory. These numbers apply to rule-based agents on one host.

**What is the security boundary?** The API separates owner cookies, operator reads and worker bearer sessions. The bootstrap authorizes registration. The instance token authorizes scoped operations. Local workers have access to a private broker and reviewed fixtures, so a compromised host remains outside the trust model.

## Phase 3 implementation questions

**What does a DAG express?** A directed edge A → B means B requires successful completion of A. No directed cycle may exist. Disconnected components can run independently. In a diamond, both branches must finish before the join.

**How does Kahn's algorithm detect a cycle?** Store outgoing adjacency lists and incoming counts. Start a deque with all zero-count vertices. Remove each vertex and decrement the counts of its children. A child reaching zero joins the deque. If fewer than V vertices are removed, a cycle blocks the remainder. A blocked vertex need not itself lie on the cycle. The order is a valid topological ordering. Each vertex and edge is visited once, so time and space are `O(V + E)`.

**Why separate validation and readiness?** Topological order proves a possible order before any side effects. Runtime readiness depends on committed success. A child's durable count drops once for each winning parent. Failed prerequisites cause skips. The scheduler reads only affected outgoing edges when settling a node.

**Why use a heap?** A heap can efficiently choose the highest-priority ready task. The key is negative priority, ready timestamp, then UUID. Push and pop cost `O(log V)`. A high-priority blocked task never enters the heap. The queue is local to one run. Low priorities can wait until higher-priority work drains. Limits on growth and time bound that wait.

**What does AsyncIO contribute?** A coroutine yields at an await so another can make progress. Database waits, controlled delays and threaded file reads can overlap. CPU-bound Python does not automatically run on several cores. The process semaphore applies backpressure before creating an invocation. A separate workflow limit bounds each run. The test barrier verifies overlap without assumptions about elapsed time.

**Why distinguish tasks and attempts?** A task is the logical request. An attempt is a timed claim with its own identity, generation and disposition. An initial wait precedes any claim. A retry wait preserves past attempts. A deferred winner reference and unique indexes keep two physical executions from both becoming authoritative.

**Where are the transaction boundaries?** Admission commits frozen specifications and dependencies before dispatch. Claims commit before executing user work. A fresh transaction checks the same live generation and deadline, writes results and context and releases children. No long-lived agent invocation holds a database session. The browser reads the committed event sequence.

**How does optimistic concurrency work here?** Draft writes use quoted ETags. Concurrent context writers carry their observed revision. Rebase a stale append only after proving the destination is empty and all input keys retain the same immutable values. Row locks serialize the final check and update. The per-task winner separately protects logical completion.

**What happens if two requests start the same workflow?** Lock the row, compare the workflow-scoped key and original revision digest, and allow only CREATED to queue. One request creates tasks. A matching replay returns current status and a different command conflicts. A capacity lock limits concurrent admissions of different workflows.

**How do failures and cancellation race with success?** Mark blocked descendants SKIPPED. Fail-fast also cancels other unfinished work. Continue-independent preserves unrelated successes but still fails the run. A cancellation that commits first revokes publication authority. An accepted success remains in history. Cooperative cancellation stops local coroutines, while database guards reject a late result even if the computation ignored the signal.

**How can a graph grow safely?** Reserve identities for a small planner template. Validate the complete proposed graph under the workflow lock, check current permissions, bound depth, size and message cost, and allow new prerequisites only on waiting joins. Commit expansion and planner output together. A competing stale completion cannot add a second copy.

**Why own this scheduler and defer distribution?** Owning readiness, queue ordering and transactional guards makes each invariant inspectable. A local heap, semaphore and cancellation signal are process state. Multiple hosts need authenticated claims, delivery reconciliation, leases and stale-worker fencing. Those requirements are separate Phase 4 work.

## Phase 2 implementation questions

**How is an agent different from an ordinary service?** Both can be typed software components. Here an agent has a registered role, version, capabilities, constraints and authority to contribute to an exchange. The planner can propose allowed work. A host service decides whether it is permitted. None of this requires a model.

**How do the four roles collaborate?** The planner proposes a bounded sequence. Analysis publishes observations to its task key. Verification uses that key and reopens the source. Synthesis combines both keys and joins verdicts by finding ID. The host rejects a report that differs from this partition. A fresh reader can reconstruct the outcome from PostgreSQL.

**How does discovery choose between candidates?** Filter by owner, active revision, scope, pinned membership, all required capabilities and grants. Prefer the most optional matches, then higher priority, then smaller UUID. An extra optional match can beat a higher priority. No eligible match yields an explicit failure. A single pass over `n` candidates costs expected `O(n × (c + q))` with sets for `c` advertised and `q` requested items. Database query cost is separate. A stable winner need not share load fairly.

**Why use a protocol inside one process?** A typed envelope constrains payloads and names the actor, intended recipient, task, workflow, deadline and protocol. Transport-independent validation, logging and durable receipts make a future authenticated transport possible. Authentication still has to establish the actor outside the message.

**Correlation or causation?** Correlation groups all 17 messages in the example. Causation points to one specific predecessor. The verification request follows that task's acceptance, while all three delegation proposals share the planner's result as their parent.

**Delegation or scheduling?** Delegation answers which authorized participant can handle a particular input. Scheduling determines when dependencies permit execution and which ready work gets capacity. The current example calls roles in a fixed sequence and leaves the draft in `CREATED`.

**How can two agents safely write shared context?** Each reads a revision and proposes a patch. Under the row lock the host refreshes the workflow, compares versions and increments exactly once. If both read 1, one writes 2 and the other gets `STALE_CONTEXT`. A fresh check can permit its disjoint key at revision 3. Append-only keys retain attribution and prevent silent overwrites. Lock contention and JSONB rewrite cost limit this approach to bounded contexts.

**What makes a replay idempotent?** After permission checks the bus compares the canonical digest for a message UUID. An identical replay gets the recorded receipt without another event or patch. A changed payload conflicts. A new ID cannot repeat a completed step. This is a guarantee for recorded effects within the database, with no guarantee that external computation ran only once.

**What bounds autonomy?** Only a root planner may delegate to approved specialists. The host checks proposal ancestry, repeated assignments, remaining time, task count, encoded sizes and message count. A missing agent, cancellation or exhausted budget stops progress. No agent gets a shell or chooses a path.

**What does verification establish?** The verifier checks the workflow, snapshot, file, line, digest and claim semantics against the bytes. A declared version is observable. Inferring a live deployment would require different evidence. A missing citation stays unresolved even if the claim sounds plausible.

**Why keep a deterministic adapter?** The Phase 2 handlers provide a repeatable baseline. Phase 5 can exercise the same execution and evidence contracts with either simulated responses in CI or a separately measured local model.

**Why build the core independently?** Explicit selection, transactional receipts and concurrency policies let each invariant be tested against PostgreSQL. The cost is maintaining those contracts ourselves. Nanda Town supplied conceptual inspiration for capability-based cooperation. There is no claim of protocol compatibility or connection to it.

## Phase 1 implementation questions

| Question | Explanation |
| --- | --- |
| Why FastAPI? | Typed inputs, dependency injection, lifespan hooks and generated OpenAPI let the gateway expose a narrow contract while sharing Python domain types with future workers. |
| What makes a request asynchronous? | Awaiting psycopg through SQLAlchemy yields the event loop during network waits. Argon2 work runs in bounded background threads because it would block that loop. |
| Where does a transaction end? | A request-scoped AsyncSession tracks ORM changes. The dependency exits its transaction before sending the response, committing successful changes and rolling back failures. Concurrent requests do not share mutable sessions. |
| Why migrations? | Alembic versions the PostgreSQL schema independently of server startup. A scratch schema tests upgrade, rollback and replay. Drift checks compare ORM metadata with the migrated database. |
| Authentication versus authorization? | The signed cookie and account lookup establish identity. Owner predicates and grants decide which records that identity may touch. Knowing a UUID gives no access. |
| Why hash passwords instead of encrypting them? | Login needs a verification operation. Argon2id verifies a candidate against a salted, memory-intensive hash. Reversible encryption would require protecting a decryption key for all accounts. |
| How does logout work across devices? | Increment the account epoch under lock. Every older signed session fails its next epoch check. This trades device-specific logout for one simple revocation operation and an account lookup per request. |
| How do edits avoid lost updates? | Select the owned row for update and compare the ETag to its current revision before mutating. A concurrent stale writer receives 412. |
| What do constraints and indexes buy? | Unique identity and creation keys handle races. Foreign keys prevent orphans. A composite index supports paginated owner history with creation time and UUID as a stable boundary. |
| Liveness versus readiness? | A live process can answer HTTP while PostgreSQL is down. Readiness checks the installed revision with a deadline and returns 503 during an outage. |
| How do you debug safely? | A validated UUID ties a response to a structured log and draft event. Route templates, status and duration support diagnosis without storing credentials or sensitive request bodies. |

The remaining questions concern the proposed execution platform. Describe those interactions in the future tense until each has runtime evidence.

## Explain the system in a minute

An owner submits a bounded graph. Specialists are selected by capability. A Python scheduler validates the graph and commits ready tasks with dispatch records in PostgreSQL. Independent workers pull Redis Stream entries when they have capacity and claim a leased attempt through the control API. A model router checks permissions, capabilities, health and token limits. A verifier checks evidence against an immutable snapshot before synthesis. The owner can replay the stored events behind the dashboard.

## Questions worth practicing

| Question | Reasoning to defend | Cost or alternative to mention |
| --- | --- | --- |
| Why Python for a mostly I/O service? | Sharing validation, scheduler and adapter code across processes is valuable. FastAPI fits asynchronous handlers. | Node.js would align browser and server languages. Keep CPU work away from the Python event loop. |
| Why split workers first? | Execution time and crash risk differ from request handling. Other modules benefit from one commit boundary. | Microservices bring independent scaling and network failure modes. Extract only at a measured boundary. |
| How does concurrency help on one laptop? | Await independent I/O within a slot limit. A join still waits for every required success. | Threads can bridge blocking I/O. More simultaneous model calls may increase memory pressure and latency. |
| Why not Pub/Sub? | A disconnected consumer needs recoverable pending work. Streams provide group acknowledgement and inspection. | RabbitMQ has stronger routing options. Kafka is attractive for long replay. Both add a broker decision. |
| Why PostgreSQL for variable-shaped agent output? | Foreign keys and conditional writes guard structure. JSONB carries versioned results. | MongoDB can hold flexible documents. The most important queries here cross tasks, attempts and dependencies. |
| Why build a scheduler? | The project needs explicit admission, bounded expansion and verifiable retry semantics. Kahn validation visits each node and edge once. | Frameworks accelerate prototypes. Custom logic requires race and fault tests. |
| What proves inference is real? | Record adapter kind, model revision, usage source and cache disposition. Require a local run with an actual provider response. | Fixtures establish control flow only. Cloud inference adds consent, egress and cost concerns. |
| Why use WebSockets? | Stream committed activity for one workflow and resume from its durable event cursor. | SSE simplifies one-way updates. REST polling remains available during disconnects. |
| Why skip a local cluster? | A native or Compose service pair leaves room to measure a small model. | Kubernetes becomes attractive for multiple hosts and independent rollouts. |
| Can execution happen twice? | Yes. An ambiguous publish or lost acknowledgement permits duplicates. A locked current attempt can commit the result once. | External calls can repeat. Require idempotency keys or stop for reconciliation. |

## Whiteboard drills

1. **Draw a diamond.** A unlocks B and C, both feed D. Race the two completions. Lock the workflow, re-read parent states, then guard D's PENDING to READY transition. Only the winner creates a dispatch generation.
2. **Lose a worker.** Distinguish stream idle time, last heartbeat and lease expiry. Explain why an expired attempt loses commit authority even if its output arrives before the replacement starts.
3. **Lose Redis.** Rebuild from current READY generations and due retries in PostgreSQL. Never recreate completed work from an old checkpoint.
4. **Defend a routing decision.** Filter before ranking, reserve worst-case usage, account for ambiguous timeouts and prohibit silent fallback from local to cloud or test mode.
5. **Challenge an evaluation.** Ask for the hardware, graph, actual adapter, raw samples, cold starts, failure denominator and confidence in the tail before quoting speedup.

Use the [ADRs](DECISIONS.md) for revisit criteria, the [lifecycle](WORKFLOW_LIFECYCLE.md) for exact guards and the [benchmark plan](BENCHMARKS.md) for unmeasured hypotheses.
