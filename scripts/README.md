# Development entry points

Run `python3.12 scripts/check_docs.py` from the root with Git installed. It reads the Markdown files known to Git, including untracked additions, and checks relative file links, fenced JSON, roadmap ownership and state-table reachability. It uses the repository's inline link and table conventions. It does not render Mermaid, check external URLs or prove transition guards correct.

Reserve new scripts for repeatable operations that need more than a package command, such as isolated service readiness checks and benchmark manifests. Prefer direct `uv run` and `pnpm` commands for routine development. Require explicit targets for operations that can erase local data.

Phase 1 adds `sh scripts/postgres.sh init|status|start|stop` for the checkout-local cluster and `uv run python scripts/smoke.py` for two-account HTTP verification. The [setup guide](../README.md) documents their order and side effects.
