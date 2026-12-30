# InferenceGrid

**Distributed Multi-Agent AI Orchestration & Inference Platform**

InferenceGrid is a proposed execution platform for coordinating specialized AI agents across dependency-aware workflows. Its first demonstration will analyze a pinned repository, run independent reviews and verify each finding against source evidence before writing a report.

**Phase 0 · Architecture and project initialization.** This repository contains the design, monorepo structure and documentation checks. Application code, services, migrations, model execution and benchmarks are pending. See [progress and verification](PROGRESS.md) and the [phase roadmap](ROADMAP.md).

## How a run will work

1. An authenticated owner submits a bounded graph. The agent registry selects authorized specialists by capability.
2. A custom Python scheduler validates dependencies, orders ready tasks and commits each dispatch intent with workflow state in PostgreSQL.
3. Independent workers pull from Redis Streams and acquire leased attempts. A generation check protects the accepted result when a delivery repeats.
4. The inference engine selects a compatible healthy model within the remaining budget. A deterministic test path stays visibly separate from genuine local inference.
5. A verifier checks source references. Owners follow committed events over REST or WebSockets and receive a report with evidence and limitations.

The [architecture diagrams](docs/ARCHITECTURE.md) show the proposed control, data and recovery paths.

## Proposed stack

| Area | Baseline |
| --- | --- |
| Control plane | Python 3.12, FastAPI, Pydantic, Uvicorn and AsyncIO |
| Scheduling and agents | Independently implemented DAG scheduler, typed agent messages and bounded templates |
| Storage and dispatch | PostgreSQL 17, SQLAlchemy, Alembic and Redis 7+ Streams |
| Inference | Explicit fixture adapter for tests, Ollama for genuine local inference, optional future remote adapters |
| Dashboard | React, TypeScript, Vite, pnpm and WebSockets with REST replay |
| Development | uv, Ruff, mypy, pytest, native services or optional Docker Compose |
| Operations | Structured logs, correlation IDs, metrics and trace context with optional OpenTelemetry export |

## Explore the repository

Start with the [requirements](docs/REQUIREMENTS.md) and [Autonomous Repository Intelligence demo](docs/DEMO_WORKFLOW.md). The baseline targets an Apple M3 with 8 GB of memory. Reviewing the design requires no services, GPU, paid API or model download.

| Topic | Documents |
| --- | --- |
| Design rationale | [Architecture](docs/ARCHITECTURE.md) · [Decision records](docs/DECISIONS.md) · [Interview guide](docs/INTERVIEW_GUIDE.md) |
| Execution | [Workflow lifecycle](docs/WORKFLOW_LIFECYCLE.md) · [Agent protocol](docs/AGENT_PROTOCOL.md) · [Inference strategy](docs/INFERENCE.md) |
| Interfaces and safeguards | [PostgreSQL schema](docs/DATABASE.md) · [API contracts](docs/API.md) · [Security and threat model](docs/SECURITY.md) |
| Delivery | [Benchmarks](docs/BENCHMARKS.md) · [Roadmap](ROADMAP.md) · [Progress](PROGRESS.md) · [Contributing](CONTRIBUTING.md) |

`apps/` reserves API and web entry points. The [shared package](packages/inferencegrid/README.md) separates domain modules from adapters. `tests/` organizes unit, integration, end-to-end and performance work. `infra/`, `scripts/` and `.github/workflows/` reserve development and automation boundaries.

To check the documentation from the repository root, run `python3.12 scripts/check_docs.py`. Phase 1 installation and development commands are described in [CONTRIBUTING.md](CONTRIBUTING.md). They are not runnable at this milestone.
