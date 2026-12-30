# Shared Python package

The API, workers and process demonstrations share the locked `inferencegrid` distribution. The `distributed` module contains control contracts, Redis delivery, the relay and lease coordination. Application entry points live under `apps/`.

Keep protocol types independent. Domain modules use narrow interfaces for storage, clocks and providers. Bind adapters in process entry points. Avoid imports from `apps/` and avoid opening connections at import time.
