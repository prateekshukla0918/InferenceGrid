# Interview guide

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
