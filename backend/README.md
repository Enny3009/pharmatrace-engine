# PharmaTrace – Backend

FastAPI API, Celery workers and PostgreSQL schema for the PharmaTrace platform.
See the [project README](../README.md) for the architecture overview and how to run the whole stack.

## Layout

| Path | Contents |
|---|---|
| `app/api/` | HTTP routers (`/api/v1/*`), dependencies, middleware |
| `app/services/` | Business logic: ledger, receiving, batches, stock, approvals, signatures |
| `app/models/` | SQLAlchemy models |
| `app/workers/` | Celery tasks: outbox relay, notifications, certificates, sweeps, exports |
| `migrations/` | Alembic migrations |
| `tests/` | pytest suite (uses the separate `pharmatrace_test` database) |
| `scripts/` | Operational scripts, including the demo data seed |
| `docker/` | API and worker images |
| `observability/` | Prometheus scrape config and Grafana dashboards |

## Commands (run from this folder)

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v                      # needs Postgres and Redis from docker compose
.venv/bin/alembic upgrade head            # apply migrations to the configured database
.venv/bin/python scripts/seed_demo.py    # fill a demo organization with realistic data
```

Configuration comes from `.env` (copy `.env.example`).
