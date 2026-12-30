# Backend checks

The backend workflow uses pinned actions, read-only repository access, a locked Python environment and a disposable PostgreSQL 17 service published on loopback. Its trust authentication is for the isolated job only. Never run the downgrade step against a persistent environment.
