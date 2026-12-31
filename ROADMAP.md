# Development roadmap

Phases 0–7 cover architecture, the authenticated backend, agent collaboration, DAG execution, [distributed workers](docs/DISTRIBUTED_EXECUTION.md), [local inference](docs/INFERENCE.md), [workflow recovery](docs/WORKFLOW_LIFECYCLE.md) and the [interactive dashboard](apps/web/README.md). See [verification and delivery status](PROGRESS.md) for publication and CI results. Phase 8 verified the existing fixture workflow under the [focused hardening scope](docs/SECURITY.md). Phase 9 delivered a [single-host package](infra/README.md) and a local release rehearsal. Public deployment remains pending. Requirement IDs identify primary ownership in [REQUIREMENTS.md](docs/REQUIREMENTS.md). Later phases continue to test earlier obligations. Advanced and future columns are unscheduled.

## Phase 0 · Architecture and project initialization

- **Objective** — Establish a reviewable design for an 8 GB local environment. Owns NFR-03.
- **Dependencies** — Access to the target repository and host inventory.
- **Tasks** — Assess tools, scope MVP, define process boundaries, contracts, state machines, ADRs, threat model, demonstration, measurement plan and monorepo conventions.
- **Tests** — Check requirement coverage, API and schema alignment, lifecycle guards, links, examples, Mermaid syntax and staged content hygiene.
- **Acceptance** — The design resolves duplicate delivery, budget limits and evidence handling. Planned features and unrun experiments are explicit.
- **Exit** — Record verification in [PROGRESS.md](PROGRESS.md), commit logical changes, push without rewriting history and verify remote HEAD or report a concrete authentication blocker. Await explicit Phase 1 instruction.

## Phase 1 · Backend foundation

- **Objective** — Provide an authenticated, durable foundation. Owns FR-01, FR-15, FR-17, NFR-02, NFR-05 and NFR-07.
- **Dependencies** — Phase 0 and approval to begin implementation. Python 3.12, uv and isolated PostgreSQL 17.
- **Tasks** — Package the shared library, lock dependencies, define client commands, add FastAPI settings, health/readiness, structured logs, error envelopes, signed cookies with account epochs, migrations for users, drafts and events, and owner-scoped history. Use isolated native PostgreSQL locally and a disposable service in CI. Compose remains optional and deferred.
- **Tests** — Clean install, migration up/down on disposable data, startup without paid keys, validation errors, redaction, session revocation, cross-owner denials, deterministic pagination and reconnect persistence.
- **Acceptance** — Two users can separately create and retrieve durable draft records. Request IDs link logs to events. Database failure changes readiness without exposing secrets.
- **Exit** — Verify a clean install, passing backend checks, HTTP smoke test, documentation and synchronized Git delivery. Execution routes stay absent. Stop before Phase 2 until explicitly authorized.

## Phase 2 · Multi-agent engine

- **Objective** — Make role selection, delegation and context access explicit. Owns FR-02, FR-03, FR-04 and FR-05.
- **Dependencies** — Phase 1 ownership and storage.
- **Tasks** — Add versioned agent catalog, capability matching, approved planning templates, strict envelopes, message receipts, scope checks and context revision control. Keep the engine independent of execution transport.
- **Tests** — Deterministic matches, unauthorized recipients, replay conflicts, causal loops, stale patches, disjoint writes and invalid message payloads.
- **Acceptance** — An authorized planner produces a typed, finite delegation plan. Conflicting updates cannot silently replace data.
- **Exit** — Run the [four-agent review](docs/DEMO_WORKFLOW.md), recover 17 persisted messages and four context revisions from a fresh process, verify supported claims and leave unsupported ones unresolved. Stop after publication and hosted verification. Phase 3 requires separate authorization.

## Phase 3 · DAG orchestration

- **Objective** — Execute a valid bounded graph locally. Owns FR-06, FR-07, FR-08 and FR-13.
- **Dependencies** — Phase 2 roles, grants and protocol.
- **Tasks** — Implement the independent scheduler, graph and attempt tables, actual start/validate/status/cancel/results contracts, priority ordering, concurrent local runner, template expansion, budget counters and lifecycle events. Enforce structural limits now and define the P5 token admission hook.
- **Tests** — Cycle rejection, diamond joins, priorities, slot limits, simultaneous parent commits, expansion rollback, cancellation races and both failure policies.
- **Acceptance** — A valid fixture graph reaches one terminal outcome with no premature join or cap violation. A rejected graph launches no work.
- **Exit** — Verify one- and two-slot limits with synchronization barriers, deadline equality guards, the four deterministic [scenarios](docs/DEMO_WORKFLOW.md), live authenticated API and the [one/three-slot comparison](docs/BENCHMARKS.md). Preserve the state contract for future remote claims. Stop after publication. Phase 4 requires separate authorization.

## Phase 4 · Distributed worker system

- **Objective** — Move execution to authenticated independent processes. Owns FR-09 and NFR-04.
- **Dependencies** — Phase 3 claim contract, Redis 7+ and PostgreSQL.
- **Tasks** — Add worker registrations, service authentication, heartbeat and lease handling, transactional outbox, relay, Redis consumer groups, bounded reads, pressure control, drain and queue metrics. Extend trace context to consumers.
- **Tests** — Concurrent claim race, duplicate stream entries, forged worker, over-capacity reads, stalled publication, graceful shutdown and two-worker execution.
- **Acceptance** — Two workers consume the same pool within configured slots. A committed READY task survives a transient publish failure. No duplicate winner is possible in the tested races.
- **Exit** — Verify [independent workers and disruption scenarios](docs/DEMO_WORKFLOW.md), durable outcomes, drained queues and [one versus two worker measurements](docs/BENCHMARKS.md). Stop after publication and hosted verification. Phase 5 needs separate authorization.

## Phase 5 · Intelligent inference engine

- **Objective** — Route and meter real local inference while preserving an offline test path. Owns FR-10, FR-11, FR-12 and NFR-06.
- **Dependencies** — Phase 4 worker boundary and Phase 3 limits. A pinned local artifact is needed for genuine inference verification only.
- **Tasks** — Add model registry, health probes, test and Ollama adapters, deterministic capability routing, token reservation and settlement, scoped cache, provenance, metrics and bounded fallback. Leave native batching disabled.
- **Tests** — Incompatible models, unsupported batching, changed prompts, concurrent reservations, cache isolation, timed-out calls and a separately labeled real local smoke test.
- **Acceptance** — Fixture runs need no API keys. A real local call records its revision and usage. Fallback stays in mode, honors the remaining allowance and never substitutes a fixture.
- **Exit** — Record real and fixture evidence separately, with memory observations for the small-model profile. An unavailable model leaves real inference pending.

## Phase 6 · Fault tolerance and recovery

- **Objective** — Recover safely from ambiguous delivery and process loss. Owns FR-14 and NFR-01.
- **Dependencies** — Phases 4 and 5 leases, dispatch records and provider accounting.
- **Tasks** — Add lease sweeps, idle entry inspection, persistent retry timers, checkpoint reconciliation, budget recovery, stale-fence rejection and missing stream reconstruction.
- **Tests** — Terminate a worker mid-task, restart scheduler during retry, lose Redis state, interrupt before and after acknowledgements, inject ambiguous provider responses and race cancellation.
- **Acceptance** — Recovered tasks preserve history, at most one result wins, counters reconcile and every recoverable run converges or explicitly exhausts its limits.
- **Exit** — Repeat isolated failure scenarios and document event timelines and unresolved external-effect risks.

## Phase 7 · Interactive dashboard

- **Objective** — Expose understandable live progress and historical evidence. Owns FR-16.
- **Dependencies** — Phase 6 durable lifecycle, event sequence and metrics. Node.js and pnpm.
- **Tasks** — Implement React/TypeScript views for graph, timeline, scoped agent and inference metadata, worker status for operators, cancellation and reports. Add authenticated socket subscriptions and REST replay.
- **Tests** — Reconnect gaps, duplicate events, revoked sessions, slow consumers, missing metrics, role checks, keyboard access and narrow screens.
- **Acceptance** — Refresh or reconnect reconstructs the same status as REST. Owners see only their runs. Fixture mode is visible.
- **Exit** — Complete a browser walkthrough of success, cancellation and recovery using controlled data.

## Phase 8 · Security, testing and benchmarking

The original plan below includes a broader role set and experiments. The delivered phase retained the existing four roles and controlled inputs, with one comparable end-to-end benchmark. See the [measurements](docs/BENCHMARKS.md).

- **Objective** — Validate the integrated flagship workflow and measure its limits. Owns FR-18.
- **Dependencies** — Phases 1–7 and approved immutable repository fixtures.
- **Tasks** — Assemble eight roles, read-only intake, evidence verifier and final report validation. Revisit the threat model, exercise all three demo scenarios and implement the [benchmark protocol](docs/BENCHMARKS.md).
- **Tests** — Unsupported findings, hostile repository instructions, traversal denials, untrusted rendering, isolation, redaction, bounded failure drills, all five comparison experiments and resource profiling.
- **Acceptance** — Every published finding resolves to verified evidence. No submitted code runs. Record raw measurement provenance, correctness failures and any unsupported or pending experiments.
- **Exit** — Pass required security and integration checks, publish reviewed benchmark results or documented limitations, and explicitly assess remaining deployment risks.

## Phase 9 · Deployment and documentation

**Status** — Local release preparation complete. No VM, public DNS, certificate or live demo was provisioned. Follow the [host checklist](infra/README.md) once capacity and access are available. The [release record](PROGRESS.md) distinguishes tested behavior from remaining host checks.

- **Objective** — Make the private local release reproducible. Owns NFR-08.
- **Dependencies** — Phase 8 release evidence and risk review.
- **Tasks** — Use locked application builds, native services, systemd supervision and a single HTTPS proxy. Document migration, rollback, restricted logins, backups, restoration and monitoring. The selected deployment has no Compose dependency.
- **Tests** — Local TLS, socket-only Redis, real model execution, browser replay after restart, disposable PostgreSQL restore and CI unit-file validation completed. Clean-host installation, full rollback, public access, reboot and target resource tests remain open.
- **Acceptance** — An independent operator can reproduce the release and identify which checks require a local artifact. No production or public readiness claim without the [security gates](docs/SECURITY.md).
- **Exit** — Tag only a reviewed release with verified instructions, limitations, recovery steps and retained results. Public hosting requires a separate decision.
