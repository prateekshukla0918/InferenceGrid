# Intelligent inference

## Run the real fixture review

Use the [development setup](../README.md) with PostgreSQL, test Redis, migrations and an installed Ollama CLI. This example keeps model files inside the ignored checkout. It runs on a separate loopback port. The API never downloads models from workflow input.

```sh
# Terminal one, from the repository root
export OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$PWD/.local/ollama/models"
export OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1
ollama serve
```

```sh
# Terminal two, skip the pull if the pinned model is already present
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen2.5:0.5b
IG_ENV=test sh scripts/redis.sh start
IG_ENV=test uv run --locked alembic upgrade head
IG_ENV=test IG_OLLAMA_PORT=11435 uv run --locked python scripts/inference_benchmark.py
```

The benchmark starts its own API and two independent workers. It selects the isolated test database with `IG_ENV=test` and explicitly requests `provider_mode=ollama`. It requires the exact digest below, checks provider-reported usage and verifies the evidence. A changed tag requires reviewing and updating the pin. The model runs locally. Stop this server with Ctrl+C. The [results](BENCHMARKS.md) include the software versions and measurement scope.

## Register and route models

Set `IG_MODELS` on the API before startup. Registration is a validated, read-only configuration snapshot. Restart to change it. Each entry supplies a unique tag, provider, version, capabilities, context limit, estimated memory, configured latency and relative cost. Enabled defaults to true. Here is the measured profile for the [Qwen2.5 0.5B model](https://ollama.com/library/qwen2.5:0.5b).

```sh
export IG_MODELS='[{"name":"qwen2.5:0.5b","provider":"ollama","version":"a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67","capabilities":["extract","recommend"],"context":2048,"memory_mib":1024,"latency_ms":1000,"cost_units":0}]'
export IG_OLLAMA_PORT=11435 IG_INFERENCE_CACHE_SECONDS=300
IG_EXECUTION_BACKEND=distributed uv run --locked python -m apps.api.main
```

Launch workers as described in the README, or omit the distributed setting for the local supervisor. The empty default registry preserves rule-based test workflows and rejects Ollama admission. An explicitly configured `test` model uses the fixture adapter with simulated counters. It never qualifies for Ollama work. Select `ollama` in a draft containing analysis tasks or a planner that generates them.

- The API probes [installed tags](https://docs.ollama.com/api/tags) before routing and checks the digest again after generation. These probes check local presence. The evidence verifier evaluates the claims separately. Operators must keep tags stable during calls.
- Filter by mode, availability, capability, prompt and output space and `IG_INFERENCE_MEMORY_MIB` (default 2048). Rank by configured latency then cost, or reverse these with `IG_INFERENCE_POLICY=cost`. Break ties by tag. Values are operator estimates. There is no learned predictor or monetary billing.
- A temporary connection failure, overload or provider timeout can lead to one fresh reservation on a different eligible revision in the same mode. Invalid responses and permission or budget failures stop the call.
- The adapter uses the existing async provider boundary and [non-streaming generation](https://docs.ollama.com/api/generate) with a raw prompt, [JSON schema](https://docs.ollama.com/capabilities/structured-outputs), seed 7, temperature zero and a 96-token generation cap. `IG_INFERENCE_TIMEOUT` defaults to 15 seconds, capped by the task deadline. Responses must finish normally and pass strict field and topic validation. Independent generations remain unbatched because this adapter lacks isolated per-item results, usage and cancellation in a native batch.

## Evidence and execution authority

Analysis tasks use model extraction for the component and dependency version. The performance branch adds a suggested measurement as an inference. The host binds real fixture lines and digests. The verifier independently recomputes the declarations. The planner, verdicts and report partition remain deterministic. Report mode describes consolidation, while workflow mode and the call ledger describe inference. No model is allowed to assign a verified verdict.

Workers submit only an attempt ID and generation to the private endpoint. The API checks the worker session and reconstructs the pinned input. It releases the transaction before invoking the provider. A shared asynchronous lock bounds active generations to one across workers. A database uniqueness guard prevents overlapping open reservations. The control plane rechecks workflow, worker, deadline, attempt, generation and lease at settlement. A digest binds the eventual worker result to its validated inference. A failed current-generation check prevents cache and context publication.

The workflow lock protects `used + reserved ≤ token_budget`. Each miss reserves the full configured context plus 96 tokens. This conservative choice can reject a small prompt near the end of a budget. Settlement replaces the reservation with reported input plus output counts. Ambiguous failures, missing counts and revoked calls consume the full reservation once. An overrun quarantines that revision in the running API. Cancellation cannot reverse computation already started by Ollama. After a controller crash, [startup recovery](WORKFLOW_LIFECYCLE.md) closes orphaned local attempts. Remote attempts keep their lease. An open reservation can block new generations until the owning attempt settles or loses authority.

Caching defaults off. Set a TTL of 1–900 seconds to reuse approved fixture requests with the default hypothesis. Custom claims bypass caching. The PostgreSQL cache partitions by owner and hashes the snapshot, input, prompt, model metadata and revision, generation options, schema, capability, TTL and routing policy. Only validated outputs are reusable. Cache hits get current workflow citations, consume zero new provider tokens and still require authorization. Expired values are ignored and pruned on writes. See [ADR-018](DECISIONS.md) and the [HTTP contracts](API.md).
