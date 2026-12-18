# PharmaTrace backend

FastAPI API, Celery workers and the PostgreSQL schema for PharmaTrace. See the
[project README](../README.md) for the overview and how to run the whole stack.

## Layout

| Path | Contents |
|---|---|
| `app/api/` | HTTP routers (`/api/v1/*`) and request dependencies |
| `app/core/` | Settings, security, permissions, state machines, idempotency, rate limiting, errors |
| `app/services/` | Business logic: ledger, receiving, batches, stock, approvals, signatures, cold chain, rules |
| `app/models/` | SQLAlchemy models |
| `app/schemas/` | Pydantic request and response models (the OpenAPI contract) |
| `app/workers/` | Celery tasks: outbox relay, notifications, certificates, monitoring sweeps, exports |
| `migrations/` | Alembic migrations |
| `tests/` | pytest suite, run against a separate `pharmatrace_test` database that is recreated per run |
| `scripts/` | Demo data seed and end-to-end check scripts |
| `docker/` | API and worker images |
| `observability/` | Prometheus scrape config and Grafana dashboard |

## Commands (from this folder)

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env                     # configuration is read from .env
./start.sh                               # infrastructure in Docker; API, worker and beat locally
.venv/bin/pytest                         # needs Postgres, Redis and RabbitMQ (started by ./start.sh)
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/alembic upgrade head           # apply migrations to the configured database
.venv/bin/python scripts/seed_demo.py    # demo organization with data in every workflow state
```

`./start.sh stop | restart | status | logs` manage the local processes, and `./start.sh -d` starts them in
the background. All process output goes to `logs/backend.log`.

## Check scripts

These scripts run against a running stack: the backend and the web console on port 3001.

| Script | Checks |
|---|---|
| `scripts/security_checks.sh` | Server-side permissions, the proxy only forwarding `/api/v1`, tenant isolation, session renewal, sign-out everywhere and deactivation, security headers |
| `scripts/password_reset_checks.sh` | The emailed reset link (read from Mailpit) sets a new password, works only once, and ends sessions opened before the reset |

Both create a throw-away user in the demo organization and deactivate it when they finish.
