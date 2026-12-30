# API entry point

Phase 1 will assemble the FastAPI application, settings, database lifetime and router dependencies here. Translate HTTP errors at this boundary. Pass the authenticated principal to domain services. Keep the scheduler and business rules importable without an ASGI server.
