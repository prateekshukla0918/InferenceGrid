# Contributing to InferenceGrid

Phase 0 contains design material and a documentation check. Future development commands below are contracts for Phase 1. No application package, server, migration or frontend exists yet.

## Current documentation work

Use relative Markdown links, valid Mermaid fences and strict JSON examples. Run `python3.12 scripts/check_docs.py` and `git diff --check` from the root. Inspect diagrams with a Mermaid 11 parser when editing them. Keep requirements, roadmap, ADRs, status and contract examples consistent. Record actual verification and skipped checks in [PROGRESS.md](PROGRESS.md).

## Planned development commands

Use Python 3.12 with uv and a single committed `uv.lock`. Phase 1 will define a root `pyproject.toml` mapping the installable `inferencegrid` package to `packages/inferencegrid`. Configure a build backend, runtime dependencies and a default development group. Run `uv sync --locked` from the root to create `.venv` and install the project in editable mode. Run migrations against a dedicated local database. Do not rely on global pip packages.

| Where | Planned command | Purpose |
| --- | --- | --- |
| Root | `uv run alembic upgrade head` | Apply reviewed migrations to the configured development database. |
| Root | `uv run uvicorn apps.api.main:app --reload --host 127.0.0.1` | Start the local API when P1 provides the entry point. |
| Root | `uv run ruff format --check .` and `uv run ruff check .` | Verify Python formatting and lint. |
| Root | `uv run mypy packages apps/api` | Check domain and API types. |
| Root | `uv run pytest tests/unit` and `uv run pytest tests/integration` | Run deterministic and isolated service suites separately. |
| Root | `uv run python -m inferencegrid.workers` | Launch an independent worker once P4 supplies it. |
| `apps/web` | `pnpm install --frozen-lockfile` | Install pinned client dependencies after a manifest and lockfile exist. |
| `apps/web` | `pnpm dev`, `pnpm lint`, `pnpm format:check`, `pnpm typecheck`, `pnpm test`, `pnpm build` | Reserve scripts for local development, checks and production build. |

In P1 record a compatible Node.js and pnpm version in the client tooling contract and pin exact versions when scaffolding the client. Use an app-local `pnpm-lock.yaml`. The dashboard arrives in P7. Keep frontend tooling optional for backend-only work.

## Code and review standards

- **Python** — Use snake_case modules, variables and functions, PascalCase types and UPPER_SNAKE_CASE constants. Type public interfaces, prefer explicit immutable inputs and narrow protocols, and keep blocking calls outside async request paths. Use Ruff formatting at 100 columns and strict mypy for the core. Explain any targeted suppression.
- **TypeScript** — Enable strict mode. Use PascalCase components and types, camelCase functions and state, and kebab-case utility filenames. Prefer `unknown` with validation at boundaries. Keep snake_case wire fields in a typed API layer. Use ESLint, Prettier and `tsc --noEmit`.
- **Storage and HTTP** — Use plural snake_case table names, explicit foreign keys, UTC timestamps and immutable migrations after release. Keep public routes under `/api/v1`. Preserve stable machine error codes and propagate correlation IDs.
- **Comments** — Explain scheduling order and complexity, lock order, concurrency invariants, distributed claim and acknowledgement boundaries, retry eligibility, ambiguous failures, recovery fences and non-obvious design decisions. Include the reason and a failure case where useful. Omit comments that merely repeat the code.
- **Errors and telemetry** — Classify errors at adapter boundaries, preserve exception causes internally, propagate cancellation and return sanitized responses. Emit structured JSON events with severity, operation, trace and correlation fields, duration and outcome. Never put high-cardinality IDs in metric labels.
- **Secrets and data** — Keep credentials and private snapshots outside Git. Use ignored local settings and blank example fields. Inspect staged patches for secrets, model artifacts, raw prompts, host paths and user data. Revoke and rotate exposed credentials immediately.
- **Tests** — Add focused unit cases for changed policy and regression coverage for fixes. Use fake clocks and seeded randomness. Exercise database constraints, parallel claims, reconnects and retry boundaries against isolated services. Add API ownership and error cases for new routes. Label real-model tests explicitly. Keep load tests opt-in.
- **Architecture** — Keep domain policy independent of HTTP, Redis clients and model SDKs. Record consequential changes as numbered [ADRs](docs/DECISIONS.md) with context, choice, alternatives, benefits, costs, trade-offs and revisit criteria. Link superseded records and update related schema, protocol and lifecycle documents in the same change.

## Git workflow

Use focused commits such as `docs: clarify lease expiry`, `feat(api): validate workflow ownership` or `test(workers): cover duplicate delivery`. Keep unrelated formatting separate. Before review, inspect `git diff --cached`, run the relevant checks and summarize evidence, migrations, compatibility impact and remaining limitations. Preserve shared history. Never force-push the main branch.
