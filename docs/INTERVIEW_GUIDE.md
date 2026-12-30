# Interview guide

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

**How would a model change this design?** Current handlers use rules and the provider test double echoes text. A future model would generate uncertain outputs with latency and budget costs. The host must keep validating schemas, evidence and permissions independently of the model.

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
| Why use WebSockets? | Change filters for multiple topics on one authenticated connection. Resume from durable event cursors. | SSE simplifies one-way updates. REST polling remains available during disconnects. |
| Why skip a local cluster? | A native or Compose service pair leaves room to measure a small model. | Kubernetes becomes attractive for multiple hosts and independent rollouts. |
| Can execution happen twice? | Yes. An ambiguous publish or lost acknowledgement permits duplicates. A locked current attempt can commit the result once. | External calls can repeat. Require idempotency keys or stop for reconciliation. |

## Whiteboard drills

1. **Draw a diamond.** A unlocks B and C, both feed D. Race the two completions. Lock the workflow, re-read parent states, then guard D's PENDING to READY transition. Only the winner creates a dispatch generation.
2. **Lose a worker.** Distinguish stream idle time, last heartbeat and lease expiry. Explain why an expired attempt loses commit authority even if its output arrives before the replacement starts.
3. **Lose Redis.** Rebuild from current READY generations and due retries in PostgreSQL. Never recreate completed work from an old checkpoint.
4. **Defend a routing decision.** Filter before ranking, reserve worst-case usage, account for ambiguous timeouts and prohibit silent fallback from local to cloud or test mode.
5. **Challenge an evaluation.** Ask for the hardware, graph, actual adapter, raw samples, cold starts, failure denominator and confidence in the tail before quoting speedup.

Use the [ADRs](DECISIONS.md) for revisit criteria, the [lifecycle](WORKFLOW_LIFECYCLE.md) for exact guards and the [benchmark plan](BENCHMARKS.md) for unmeasured hypotheses.
