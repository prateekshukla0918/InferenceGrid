# Persistence

Provide repositories and transaction boundaries for state, budget reservations, events and dispatch records. Keep Redis publication and model calls outside database transactions. Phase 1 implements accounts, draft storage, event records and Alembic migrations here.
