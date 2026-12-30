# Requirements and delivery boundaries

Proposed behavior. Phase 0 produces the design only. The MVP is a private, single-host deployment with independent worker processes, a verified fixture path and an opt-in real local model. A person must be able to run the repository analysis without purchasing API access. Each phase below owns the first acceptance check for that row. Later phases extend and retest it in the [roadmap](../ROADMAP.md).

Only the MVP column gates delivery. Advanced features require evidence of need and a separate implementation decision after the baseline. Future extensions require new scope and are unscheduled.

The Phase 2 acceptance checks use the [local interaction profile](AGENT_PROTOCOL.md) on a test-mode draft. The collaboration tests exercise registry selection, a bounded planner, evidence review, PostgreSQL receipts and conflicts between distinct writers. The [delivery record](../PROGRESS.md) distinguishes these results from the eventual execution platform.

The [Phase 3 demonstrations](DEMO_WORKFLOW.md) and PostgreSQL integration tests exercise graph admission, independently scheduled branches, bounded planner expansion, deadlines, cancellation and result history. The current profile allows one invocation per task. No model tokens are consumed.

## Functional requirements

| ID | Phase | MVP acceptance check | Advanced feature | Future extension |
| --- | --- | --- | --- | --- |
| FR-01 | P1 | A user can register, sign in and revoke a session. A second user cannot read or control the first user's workflows. | Scoped sharing and role grants | Federated organizations |
| FR-02 | P2 | Register a versioned agent and return only authorized, enabled agents matching every required capability. | Rank candidates by measured reliability | Federated discovery |
| FR-03 | P2 | A planner decomposes a goal into a bounded template and delegates each step to an eligible role. Reject unauthorized targets. | Adaptive decomposition | Cross-system delegation |
| FR-04 | P2 | Validate, correlate, persist and deduplicate typed messages. Reject unknown major versions. | Schema negotiation | Cross-platform protocol bridge |
| FR-05 | P2 | Read a workflow snapshot and write a scoped patch with a matching revision. Reject stale writers. | Merge disjoint patches automatically | Replicated shared context |
| FR-06 | P3 | Reject cycles and unknown references. Run a join only after all parents succeed, with deterministic ready ordering. | Resource-weighted priorities | Cross-workflow dependencies |
| FR-07 | P3 | Permit a planner to instantiate an approved subgraph within hard limits. Reject an unsafe expansion atomically. | Arbitrary validated append-only plans | Human-approved replanning across runs |
| FR-08 | P3 | Start independent ready siblings together when two slots are available. Enforce configured limits. | Adaptive parallelism | Heterogeneous accelerators |
| FR-09 | P4 | Register a worker, dispatch through a consumer group, respect free slots and stop assignment when drained or stale. | Multiple capability pools | Elastic multi-host workers |
| FR-10 | P5 | Choose a healthy local model matching capabilities and context. Try one compatible alternative if policy and budget allow. | Measured latency and cost routing | Learned selection |
| FR-11 | P5 | Exercise the same contract with a labeled fixture adapter and an Ollama adapter. Never substitute fixtures on real runs. | Opt-in remote provider | Multiple serving regions |
| FR-12 | P5 | Cache only eligible owner-scoped responses. Bypass on mismatch and send one independent request per call by default. | Batch compatible items on explicitly supported backends | Adaptive batch windows |
| FR-13 | P3 | Enforce task, depth, iteration and deadline caps at admission and expansion. P5 adds atomic token reservations before provider calls. | Per-owner aggregate quotas | Organization cost allocation |
| FR-14 | P6 | Recover work after worker loss with finite retries and at most one committed result per task. | Quarantine and operator replay | Regional disaster recovery |
| FR-15 | P1 | Persist workflow identity, ownership and state across a database client restart. Add recoverable checkpoints and replay in P6. | Selective resume from checkpoint | Archived run restoration |
| FR-16 | P7 | Observe an authorized live run, reconnect after a gap and reconcile with persisted events. | Trace explorer | Shared operations console |
| FR-17 | P1 | Page through personal workflow history in stable order and exclude other owners. P3 adds task outcomes. | Search by model and failure category | Cross-project analytics |
| FR-18 | P8 | Produce a report tied to a pinned snapshot. Every published finding has verified evidence and unsupported claims are excluded. | Independent second verifier | Multi-repository evidence graph |

## Non-functional requirements

| ID | Phase | MVP acceptance check | Advanced feature | Future extension |
| --- | --- | --- | --- | --- |
| NFR-01 | P6 | Reliability. Inject failures at publish, claim and commit. Each run converges to a terminal state after service restoration within its retry and time limits. | Scheduled fault drills | Multi-region failover |
| NFR-02 | P1 | Security. Deny cross-owner access, keep secrets out of logs and default to local-only operation. P8 gates repository intake and the full threat review. | Managed key rotation | External identity federation |
| NFR-03 | P0 | Maintainability. Document module ownership, dependency direction, trade-offs and how policy changes are reviewed. | Enforced import checks | Independent module releases |
| NFR-04 | P4 | Scalability. Attach a second worker without changing graph code. Demonstrate capacity bounds and flow control under saturation. | Workload-specific pools | Autoscaling |
| NFR-05 | P1 | Observability. Correlate a request with durable events and redacted logs. P4–P7 propagate identifiers to workers and inference. | Export sampled traces | Long-term fleet analytics |
| NFR-06 | P5 | Resource efficiency. Run fixtures on an 8 GB host without a GPU, default to one worker slot and one model call, and bound queued work. Measure in P8. | Tune concurrency from measurements | Accelerator placement |
| NFR-07 | P1 | Testability. Run deterministic tests without paid services or model downloads. Mark integration and real inference suites separately. | Property-based fault injection | Continuous chaos exercises |
| NFR-08 | P9 | Reproducibility. A clean checkout with pinned tools and documented prerequisites can migrate, run and tear down a local demo. | Automated environment checks | Portable deployment bundles |

## Scope gates

The first runnable foundation belongs to P1. An agent message alone cannot schedule work. A test double can prove orchestration behavior but cannot establish model quality. Public multi-tenancy, arbitrary code execution, remote inference, Kubernetes, unsupported batching and performance targets are outside MVP acceptance. The [benchmark plan](BENCHMARKS.md) defines how to gather evidence before broadening scope.
