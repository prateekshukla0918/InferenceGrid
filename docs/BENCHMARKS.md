# Benchmark protocol

**All experiments are pending.** Phase 0 defines how to measure the platform. There are no throughput, reliability, memory or latency results. The numbers below specify workload inputs and sampling decisions only.

## Reproducibility manifest

- Target the inspected Apple M3, 8 CPU cores, 8 GiB unified memory, arm64 macOS. Record the exact machine, OS build, power mode, battery or AC, available disk, baseline memory pressure and swap. Close unrelated heavy applications and record thermal throttling. Keep native services and a Compose VM in separate cohorts.
- Record Git SHA, clean-tree status, Python and dependency lock hashes, PostgreSQL and Redis versions and settings, process counts, per-worker slots, connection pool size, inference slot count, timeout and retry policy, stream settings, logging level and trace sampling. Use loopback with one API process.
- Freeze the fixture digest, ordered inputs, graph revision, random seeds, arrival pattern, concurrency, run length, cache state and fault trigger. For real calls pin adapter, server, model artifact, quantization, tokenizer, template, prompt corpus, context limit, output cap and decoding parameters. Keep provider data local and sanitized.
- Establish a deterministic workload with eight nodes following the [demo graph](DEMO_WORKFLOW.md), fixture-backed outputs and a fixed 50 ms simulated I/O wait per node. Add a second suite using actual analysis over a pinned, approved small repository. Use the same prompt set within real-provider pairs. Fixture timings characterize orchestration only.
- Use a closed loop with one client for latency, then four clients for saturation, one outstanding workflow per client. Start with one worker, one slot and caching off. Hold the dataset and all non-treatment settings fixed. Stop and record the reason on sustained memory pressure, uncontrolled swapping or failed safety limits.

## Procedure

1. Isolate a disposable database schema, Redis prefix and fixture namespace for each run. Verify empty queues and no abandoned reservations. Check readiness and record an idle CPU and memory baseline.
2. Separate cold model load and first-call latency from steady state. Warm each fixture configuration with 10 unmeasured runs, then measure 100 submissions in each of five repetitions using seeds 11–15. Alternate A/B order by repetition. Record failures, throttles, timeouts and all raw timestamps. Never silently discard slow trials.
3. For real local inference, first run a feasibility pilot. If feasible, use two warm-ups and ten measured workflows per repetition over three paired repetitions with seeds 11–13. Report the small sample explicitly. If a configuration cannot run, keep results pending and record why. Do not pool synthetic and real samples.
4. Capture process-local spans with a monotonic clock. Compute cross-process intervals from PostgreSQL timestamps written by the same authority. Capture end-to-end times at the load generator, including queueing. Avoid subtracting unrelated host clocks. Sample per-process CPU time, RSS, system pressure and swap once per second, including the model server or VM separately.
5. Drain or classify every admitted workflow up to its declared deadline and bounded settlement grace. Reconcile counts against durable task and attempt IDs. Verify equivalent outputs, evidence coverage, no duplicate winners and budget compliance before comparing speed. Retain failed correctness runs as failed experiments.
6. Store a manifest, sanitized event samples, resource samples and summaries under ignored `benchmark-runs/<run-id>/`. Report per-repetition results, counts, paired differences, median and range across repetitions. Publish only reviewed aggregates with the exact reproduction command once the harness exists.

## Metrics and denominators

| Measure | Calculation |
| --- | --- |
| Task throughput | Unique logical tasks that reach SUCCEEDED divided by measured wall seconds from first submission through drain. Count retries separately. |
| End-to-end workflow latency | Client time from submitting start to observing a terminal event. Split COMPLETED, FAILED and CANCELLED. Report unresolved runs as censored, plus admission rejects separately. |
| P50, P95, P99 | Sort each homogeneous latency series and use nearest rank `ceil(p × n)`, one-based. Publish n, units and maximum. Mark P95 below 20 observations and P99 below 100 as insufficient, with an explicit small-tail warning even above these thresholds. |
| Queue wait | Per generation, accepted attempt start minus READY time. Report retry backoff separately. Track never-claimed generations as censored. |
| Worker utilization | Integral of busy slots over time divided by integral of online schedulable slots over the same interval. Track drain time separately and exclude it from both terms. |
| Inference latency | Per real invocation from adapter dispatch through complete response or error. Separately report routing, slot wait, cold load, cache lookup, fallback and total logical call time. |
| Cache hit rate | Authorized valid hits divided by eligible lookups, excluding bypasses. Report misses, bypasses and cache outages separately. |
| Workflow success rate | COMPLETED divided by all admitted measured runs. Show failed, cancelled and unresolved counts. Track admission rejections outside this ratio. |
| Recovery time | Time from recorded injected worker stop to replacement attempt claim for the same task. Also report time to successful commit, lost attempts and unrecovered trials. |
| CPU and memory | CPU seconds divided by elapsed seconds in core equivalents, plus mean and peak sampled RSS per process, host pressure and swap delta. Do not sum shared pages as unique physical memory. |

Report undefined ratios as unavailable when the denominator is zero. Retain raw samples for recomputing percentiles. Do not average per-run percentiles into a pooled percentile.

## Comparison matrix

| Experiment | A | B | Controls and primary observations | Status |
| --- | --- | --- | --- | --- |
| Scheduling | One slot, serial ready tasks | Two slots, parallel ready tasks | One worker, identical eight-node graph and fixture wait. Check join order, latency, CPU and peak memory. | Pending |
| Worker count | One worker with two slots | Two workers with one slot each | Equal total capacity, same clients and stream. Compare throughput, queue wait, utilization and process overhead. | Pending |
| Cache reuse | Cache bypass | Eligible cache enabled | Fixed approved non-sensitive deterministic corpus with a repeated half and explicit warm-up. Compare hits, avoided calls, output equivalence and end-to-end time. | Pending |
| Routing | Fixed eligible local model | Capability-filtered priority selection | Same task mix and limits. Neither arm bypasses safety filters. Count unsupported requests, selection quality, latency and token usage. Record any model load changes. | Pending |
| Recovery | Normal completion | Terminate the claiming test worker after a designated claim | Two workers, one slot each. Use the same task and timing trigger per pair. Compare terminal success, retries and extra latency. Measure recovery interval only in fault arm. | Pending |

First establish correctness in the fixture suite. Publish model comparisons only for genuine model calls with identified revisions and equivalent evidence checks. No performance target or deployment sizing is inferred from this protocol.
