# Contributing to InferenceGrid

Use the [local setup](README.md) to initialize the isolated Phase 1 backend. Keep later-phase agent execution, worker and browser changes separate.

## Current documentation work

Use relative Markdown links, valid Mermaid fences and strict JSON examples. Run `python3.12 scripts/check_docs.py` and `git diff --check` from the root. Inspect diagrams with a Mermaid 11 parser when editing them. Keep requirements, roadmap, ADRs, status and contract examples consistent. Record actual verification and skipped checks in [PROGRESS.md](PROGRESS.md).

## Development commands

Use Python 3.12 with uv and the committed `uv.lock`. Hatchling packages `apps` and `packages/inferencegrid`. Run `uv sync --locked` at the root for the editable install including development dependencies. Use `uv sync --locked --no-dev` for runtime dependencies only. Migration and test commands require their own target databases.

| Where | Command | Purpose |
| --- | --- | --- |
| Root | `uv run alembic upgrade head` | Apply reviewed migrations to the configured development database. |
| Root | `uv run python -m apps.api.main` | Start the API with validated host and port settings. |
| Root | `uv run ruff format --check .` and `uv run ruff check .` | Verify Python formatting and lint. |
| Root | `uv run mypy` | Check application, domain, test and script types. |
| Root | `uv run pytest tests/unit` and `uv run pytest tests/integration` | Run deterministic and isolated service suites separately. |
| Root | `uv run python -m inferencegrid.workers` | Launch an independent worker once P4 supplies it. |
| `apps/web` | `pnpm install --frozen-lockfile` | Install pinned client dependencies after a manifest and lockfile exist. |
| `apps/web` | `pnpm dev`, `pnpm lint`, `pnpm format:check`, `pnpm typecheck`, `pnpm test`, `pnpm build` | Reserve scripts for local development, checks and production build. |

The worker and client commands are reserved for future phases. Node.js 26.14.0 and pnpm 12.26.0 are the locally observed pair. Revalidate and pin client versions and an app-local `pnpm-lock.yaml` when scaffolding the dashboard in P7.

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
