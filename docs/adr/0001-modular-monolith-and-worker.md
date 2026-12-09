# ADR-0001: FastAPI modular monolith with a PostgreSQL-backed worker

Status: Accepted (2026-12-07)

Context: see TRD section 14, ADR-001.

Decision: keep FastAPI. Replace SQLite with a fresh PostgreSQL + PostGIS database (no data migration), add Alembic, and run inference in a separate worker process that uses the database as its queue.

Consequences:
- No rewrite, one language end to end, no Redis to run.
- Throughput is what one or two CPU workers can do. That is enough for a thesis; add workers or a GPU machine later.
- The worker is a second compose service (`python -m app.worker`).
