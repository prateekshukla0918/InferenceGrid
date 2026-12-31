# InferenceGrid dashboard

Follow the [local startup instructions](../../README.md). Vite listens only on `127.0.0.1:5173`. It proxies HTTP and WebSocket requests under `/api/v1` to loopback port 8000. Set `IG_PORT` for both processes to change the API port. Keep the browser origin in the API allowlist. The client uses the HttpOnly session cookie and keeps its CSRF value in memory. Only the control plane communicates with storage, workers and Ollama.

## Using Studio and the monitor

- **Workflow Studio** opens a blank graph. Connect right to left, or add a prerequisite in task settings. Double-click an edge or remove it from the prerequisite list. Drag to arrange nodes, use Auto layout to reset and zoom to inspect wide graphs. The API saves dependencies, inputs and limits. Canvas positions are temporary.
- **Validate** checks the draft against the active agent registry and configured provider. A saved draft can still need repairs. Saving changes and starting a run use the loaded revision. On a conflict, review the latest draft before discarding your local edits.
- **Monitor** follows committed history, reconnects from the last contiguous sequence and uses bounded REST polling when disconnected. Select a task for attempt details, worker, result and evidence. Operators can inspect infrastructure. A workflow owner sees only authorized execution data.
- **Recovery** lists scheduled retries, recovery events and dead letters. A qualifying exhausted failure allows a separate draft. Starting that draft reruns the whole graph with a new budget.
- **Inference** distinguishes simulated calls, cache hits, provider failures and local model execution. **Report** displays the server's evidence verdicts. A successful task alone cannot establish a claim.

## Verification

Run `pnpm lint`, `pnpm format:check`, `pnpm typecheck`, `pnpm test` and `pnpm build` in this directory. These checks also run on GitHub Actions without a model or local credentials.

The opt-in browser test uses installed Google Chrome in a temporary profile. It creates a real account by default, provisions the template and leaves two workflows in the target database. Use the isolated test database after migration. For a deterministic run with inference accounting, launch the API from the repository root with the following settings.

```sh
export IG_ENV=test
export IG_ALLOWED_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:8000"]'
export IG_MODELS='[{"provider":"test","name":"fixture:review","version":"v1","capabilities":["extract","recommend"],"memory_mib":1,"latency_ms":1}]'
uv run --locked python -m apps.api.main
```

Start Vite in another terminal and run `pnpm test:e2e` from this directory. The registered test adapter simulates inference. With no registered provider, ordinary deterministic reviews work but produce no usage ledger for the test to assert.

For the real-model walkthrough, use the [Ollama profile](../../docs/INFERENCE.md) in place of the test model. Start the distributed test API and a worker with matching `IG_ENV=test`, pool and Redis settings. Use `IG_E2E_OLLAMA=1 pnpm test:e2e`. Set `IG_E2E_CREDENTIALS` to a private file containing JSON fields `email` and `password` for an existing dedicated test operator to cover worker and model views. This test never changes roles. Set `IG_SCREEN_DIR` to an ignored directory to retain screenshots. The failure case uses a custom hypothesis that bypasses cache and exceeds a one-token allowance.
