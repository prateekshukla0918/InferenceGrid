# Development entry points

Reserve scripts for repeatable operations that need more than a package command, such as isolated service readiness checks and benchmark manifests. Prefer direct `uv run` and `pnpm` commands for routine development. Require explicit targets for operations that can erase local data.
