# Shared Python package

Phase 1 will package this tree as `inferencegrid` via a root `pyproject.toml` with a `packages/` source root. The API and worker will share the same locked distribution.

Keep protocol types independent. Domain modules use narrow interfaces for storage, clocks and providers. Bind adapters in process entry points. Avoid imports from `apps/` and avoid opening connections at import time.
