# Local services

Phase 1 uses native PostgreSQL through `sh scripts/postgres.sh` and a disposable CI service. Compose remains optional future work. Phase 4 introduces Redis Streams. Use loopback ports, health checks, accelerator-independent images and named volumes. Allow native services via environment settings so development can skip the VM.
