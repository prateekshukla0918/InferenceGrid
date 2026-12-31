# Benchmark protocol

## Phase 8 · Focused verification

At `5f328f0` the existing Phase 5 harness ran once on the Apple M3 with 8 GiB RAM, Python 3.12.16 and Ollama 0.40.22. The [local inference setup](INFERENCE.md), Qwen2.5 0.5B Q4_K_M digest, two workers, fixture, excluded warmup, three fresh-owner pairs and 300-second cache matched Phase 5. Run from a synced environment with `IG_ENV=test IG_OLLAMA_PORT=11435 /usr/bin/time -l .venv/bin/python scripts/inference_benchmark.py`. See the sanitized sample record in `docs/measurements/phase8.json`.

| Six-task review | Queue to completion, ms | Median, ms | Tasks/s at median | Median summed provider time, ms |
| --- | --- | ---: | ---: | ---: |
| Uncached | 844.289, 778.452, 782.283 | 782.283 | 7.67 | 358 |
| Cached | 483.025, 519.313, 461.269 | 483.025 | 12.42 | 0 |

Each miss charged 149 tokens. All nine repeat calls hit cache and charged zero. Within each pair the harness checked matching unresolved findings and both expected declarations. Median elapsed time fell 38.3% on cache hits. Throughput divides six accepted tasks by median workflow seconds. The provider column sums three call latencies per review before taking the median. Phase 5 medians were 771.092 and 503.001 ms. Small differences across sessions do not establish a trend. This harness excludes dashboard polling and cannot measure the socket query change.

Ollama reported 456,361,245 loaded model bytes. The benchmark command reported maximum RSS of 143,769,600 bytes, 3.86 user CPU seconds and 0.39 system seconds over 7.93 seconds including setup and warmup. These scopes do not measure combined host peak memory. Cache hits avoid provider work while scheduling and verification still run. No production capacity or tail-latency conclusion follows from three pairs.

## Phase 5 · Ollama response cache

The [reproduction steps](INFERENCE.md) run `scripts/inference_benchmark.py` against the bundled fixture. The raw measurements in `docs/measurements/phase5.json` came from runtime commit `31882c4` on an Apple M3 with 8 GiB RAM, macOS 27.2.1, Python 3.12.16 and Ollama 0.40.22. Ollama reported 456,361,245 bytes for the loaded Qwen2.5 0.5B Q4_K_M model via `/api/ps`. This figure excludes other processes and does not measure peak resident memory.

After one excluded warmup, each pair used a fresh owner and two consecutive six-task reviews with a 300-second cache lifetime. Both Redis workers participated. PostgreSQL timestamps measure queue admission through workflow completion. Provider time sums the three adapter calls and post-call revision checks. Worker startup, account creation and draft creation are excluded.

| Pair | Miss, ms | Hit, ms | Provider time on miss, ms |
| --- | ---: | ---: | ---: |
| 1 | 721.278 | 503.001 | 357 |
| 2 | 771.092 | 575.057 | 365 |
| 3 | 807.455 | 476.332 | 378 |
| **Median** | **771.092** | **503.001** | **365** |

The median workflow took **34.8% less time** on a hit. Each first review used 107 prompt and 42 generated tokens across three real calls. Each repeat had three cache hits and zero new tokens. Both paths produced the same verified declarations and unresolved claims. Scheduling, health checks, transactions and deterministic verification still run on a hit. Three ordered pairs with a warm model on one host cannot establish cold-start, tail latency or production throughput.

## Phase 4 · Independent worker processes

On 30 December 2026 five alternating pairs ran from clean commit `8a45f7f053957f06a60fbdc7cec2987972b83845`. The raw file `docs/measurements/phase4.json` contains the hardware and lockfile fingerprint, task-by-task measurements, workflow IDs, loss event and medians. The host was an Apple M3 with eight cores and 8 GiB RAM running arm64 macOS 27.2.1, Python 3.12.16, PostgreSQL 17.12 and Redis 8.12.2 over private sockets. Other desktop activity and thermal conditions were uncontrolled.

```sh
mkdir -p benchmark-runs/phase4
IG_ENV=test uv run --locked python scripts/distributed_benchmark.py > benchmark-runs/phase4/results.json
```

Start the two test services and migrate the test database first. For each sample the harness starts a loopback API, launches fresh workers with one slot each, warms up once and measures one six-task review. The planner, three analyses, verifier and synthesizer use deterministic rules with the same 50 ms asynchronous wait at each invocation. Workflow concurrency is three, global capacity four. Heartbeats run every 200 ms, the stale threshold is 1 s and the lease lasts 2 s. Provisioning, draft creation, warmup and worker startup are excluded from elapsed time. Test records persist.

| Pair | One worker, ms | Two workers, ms |
| --- | ---: | ---: |
| 1 | 591.570 | 513.768 |
| 2 | 569.658 | 523.442 |
| 3 | 563.216 | 530.556 |
| 4 | 570.648 | 499.624 |
| 5 | 568.861 | 511.062 |

| Median | One worker | Two workers |
| --- | ---: | ---: |
| Workflow duration, ms | 569.658 | 513.768 |
| Successful tasks per second | 10.533 | 11.678 |
| Mean READY to claim, ms | 54.592 | 31.036 |
| Mean READY to publication confirmation, ms | 51.865 | 27.995 |
| Occupied slot time | 89.599% | 51.913% |
| Peak active attempts | 1 | 2 |
| Control process CPU, ms | 232.963 | 240.644 |
| All workers CPU, ms | 19.424 | 23.624 |
| Control process peak RSS, MiB | 136.938 | 136.938 |
| Sum of worker peak RSS, MiB | 75.719 | 151.297 |

PostgreSQL timestamps span queued to finished. Throughput divides six winners by that interval. The dispatch measure includes capacity waits, relay polling, XADD and the confirmation transaction up to its timestamp. It overlaps queue wait and may end after a fast claim. Active intervals span claim to settlement. Peak counts overlaps. Utilization divides summed active time by elapsed time times worker count. It measures slot occupancy, including waits and HTTP overhead.

Process CPU deltas surround admission and terminal polling. Control CPU includes the harness. RSS uses process-lifetime high-water marks, including warmup. Summed worker peaks may occur at different times and include shared pages. Redis, PostgreSQL and other host processes are excluded. A separate SIGKILL probe measured 2,177.588 ms from the database timestamp immediately before termination to replacement claim, including 179.179 ms after lease expiry. One loss sample cannot characterize tail latency.

Two workers reduced median duration by 9.8%. Only the three analyses could overlap. Higher concurrency reduced waits for dispatch capacity, while serial planner, verifier, synthesis and serialized database work limited the gain. The measurements do not isolate broker latency or establish CPU scaling. They say nothing about LLM throughput, multiple hosts or production loads.

## Phase 3 controlled local comparison

Measured on 30 December 2026 at clean commit `9e85260d600f9487b20d52d3d2113aa10b0a2f47`. The host reported Apple M3, eight cores, 8 GiB, arm64 macOS 27.2.1 build 26B131, battery power, approximately 193 GiB free disk and 5,936 MiB swap in use both before and after sampling. Other applications and thermal conditions were uncontrolled. This is a small development measurement.

The harness used Python 3.12.16, native PostgreSQL 17.12 over the local Unix socket, one process with three available slots, the default three-connection pool with one overflow connection, and `uv.lock` SHA-256 `a051d9ed5bbf86872a7b13d2405d04a06327580378c68a535f7f1e38388733b3`. The [six-task review](DEMO_WORKFLOW.md) uses rule-based agents and a fixed 50 ms asynchronous wait per invocation. There are no model calls, distributed workers or retries.

```sh
mkdir -p benchmark-runs/phase3
IG_ENV=test uv run --locked python scripts/dag_benchmark.py > benchmark-runs/phase3/results.json
```

The test profile is mandatory. One synthetic account and twelve workflows are retained. One unmeasured warm-up per configuration precedes five measured pairs. Pair order alternates, beginning with one slot. One workflow is submitted at a time. All ten measured runs completed with six unique winners and equivalent evidence outcomes. The paired elapsed times below are in milliseconds.

| Pair | One slot | Three slots |
| --- | ---: | ---: |
| 1 | 506.05 | 349.72 |
| 2 | 496.32 | 347.07 |
| 3 | 500.42 | 347.94 |
| 4 | 496.27 | 347.95 |
| 5 | 485.08 | 347.85 |

| Median of five runs per configuration | One slot | Three slots |
| --- | ---: | ---: |
| Workflow elapsed (ms) | 496.319 | 347.941 |
| Successful tasks per run | 6 | 6 |
| Peak concurrent invocations | 1 | 3 |
| Initial readiness and claim transactions (ms) | 14.982 | 23.148 |
| Mean READY-to-claim wait per task (ms) | 42.010 | 6.056 |
| Python process CPU (ms) | 158.898 | 136.711 |

Elapsed time uses `perf_counter` from admission through supervisor completion, excluding account setup, draft creation and final inspection. The scheduling timer covers initial readiness plus heap removal and claim transactions including connection and lock waits. It excludes capacity waits, handler work and dependency updates inside settlement. It is a partial measure of scheduler overhead. Queue wait uses PostgreSQL timestamps. `process_time` includes client code and threads, excluding the database process. The Python harness reached 102.86 MiB peak RSS across the entire experiment, measured with `getrusage`. Per-configuration memory differences cannot be inferred.

Three slots reduced median elapsed time by about 29.9% on this workload. Queue waiting fell while measured claim overhead increased. Only the three analysis branches can overlap. Five samples per configuration cannot support tail, production scalability, CPU parallelism or model inference claims.

## Future benchmark plan

The remaining sections specify the larger Phase 8 experiments. They have not been run.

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
