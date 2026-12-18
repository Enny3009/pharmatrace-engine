# PharmaTrace

[![CI](https://github.com/Enny3009/pharmatrace-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Enny3009/pharmatrace-engine/actions/workflows/ci.yml)

PharmaTrace is a multi-tenant inventory and quality platform for pharmaceutical distributors
and manufacturers. It covers the path from purchase order to released stock: receiving, QA
inspection, batch release, first-expiry-first-out (FEFO) issuing, cold-chain monitoring and
compliance incidents. It is built around the data-integrity controls of FDA 21 CFR Part 11 and
EU GMP Annex 11: electronic signatures, separation of duties, and a tamper-evident audit trail.

It consists of a FastAPI backend with Celery workers and a Next.js web console.

## Features

| Area | What it does |
|---|---|
| Procurement | Suppliers with QA approval; purchase orders with draft → submit → approve, partial receipts |
| Receiving and QA | Goods receipts against orders, inspection (passed / conditional / failed), acceptance into batches |
| Batches | Release, quarantine, lift hold, recall and reject, each signed with a password re-check and a reason |
| Inventory | FEFO allocation, issue, transfers between locations, cycle counts, write-offs, movement history |
| Approvals | Second-person approval for purchase orders, large count corrections and transfers, with discussion threads |
| Cold chain | Sensor ingestion with per-device keys, manual readings, excursions with investigation and two-person closure |
| Compliance | Incidents with assignment, root cause and CAPA; configurable rules (cold-chain tolerance, count limits, transfer blocks, expiry warnings, low stock) |
| Audit | Hash-chained audit trail with full before/after values and an integrity check |
| Reports | Eight operational reports, exported to CSV or Excel in the background |
| Administration | Ten roles with fine-grained permissions, email invitations, API keys, session management |

## Design highlights

**Data integrity (21 CFR Part 11 / Annex 11).**
- Critical actions (release, quarantine, recall, write-off) require an electronic signature: the user's password again, a stated meaning and a reason.
- Every change is appended to an audit ledger. Each entry stores a SHA-256 hash of its content and of the previous entry, so any direct edit to the database breaks the chain, and the integrity check reports where.
- Separation of duties is enforced by the server, not just hidden in the UI:
  - whoever raises a request cannot approve it;
  - the inspector cannot release the batch;
  - the person who resolved an excursion or incident cannot close it.

**Correct stock under concurrency.** Stock changes go through three layers:
1. a Redis lock per inventory row (`SET NX` with expiry);
2. a PostgreSQL `SELECT … FOR UPDATE`;
3. an optimistic version column that turns a lost update into a `409`.

Out-of-date counts are refused instead of creating a negative balance.

**Reliable side effects.**
- Domain events are written to an outbox table in the same transaction as the change. A worker then relays them (`FOR UPDATE SKIP LOCKED`), so no event is lost or published for a rolled-back change.
- Every mutating endpoint accepts an `Idempotency-Key`: a retried request replays the stored response instead of running twice.

**Cold chain.**
- Readings outside a location's range open an excursion.
- If the excursion lasts longer than the configured tolerance (15 minutes by default), the stock stored there is quarantined automatically and a compliance incident is raised.
- A hold cannot be lifted while the location is still out of range.

**Web console security.**
- The browser never sees a token. The Next.js server keeps the session in httpOnly cookies and forwards only `/api/v1` calls to the backend.
- Sessions renew silently and end everywhere on sign-out, deactivation or a password change.
- Sign-in is rate-limited.

## Architecture

| Component | Technology |
|---|---|
| API | Python 3.12, FastAPI, SQLAlchemy 2 (async), Pydantic 2 |
| Database | PostgreSQL 16 with Alembic migrations |
| Background work | Celery 5 workers and beat on RabbitMQ 3.13; Redis 7 for locks, rate limits and caching |
| Documents | MinIO (S3-compatible) with object lock for certificates of analysis and report exports |
| Web console | Next.js 15 (App Router), React 19, TypeScript, TanStack Query, Tailwind CSS, typed client generated from the OpenAPI schema |
| Observability | Structured JSON logs, Prometheus metrics, Grafana dashboard |

```
pharmatrace/
├── backend/             FastAPI API, Celery workers, migrations, tests, Dockerfiles, monitoring config
├── frontend/            Next.js web console
├── .github/workflows/   CI: backend lint and tests, frontend typecheck, lint, tests and build
└── docker-compose.yml   the whole stack: infrastructure, backend and web console
```

See [backend/README.md](backend/README.md) and [frontend/README.md](frontend/README.md) for details of each part.

## Getting started

Requirements: Docker with Compose. For local development without containers, also Python 3.12 and Node.js 22.

```bash
git clone https://github.com/Enny3009/pharmatrace-engine.git pharmatrace
cd pharmatrace
cp backend/.env.example backend/.env
ln -s backend/.env .env          # docker compose reads its ${VARIABLES} from ./.env
docker compose up -d --build
```

| Service | Address |
|---|---|
| Web console | http://localhost:3001 |
| API documentation | http://localhost:8000/api/v1/docs |
| Mailpit (outgoing email) | http://localhost:8026 |

**Demo data (optional).** This creates the organization *Meridian Biologics*, with data in every workflow state:

```bash
cd backend && .venv/bin/python scripts/seed_demo.py
```

Every demo account uses the password `PharmaDemo2026!`:

| Role | Sign-in |
|---|---|
| Owner | `owner@meridian.example.com` |
| Admin | `admin@meridian.example.com` |
| Manager | `manager@meridian.example.com` |
| Inventory manager | `inventory@meridian.example.com` |
| Warehouse staff | `warehouse@meridian.example.com` |
| Procurement officer | `procurement@meridian.example.com` |
| QA officer | `qa@meridian.example.com` |
| Compliance officer | `compliance@meridian.example.com` |
| Lab technician | `lab@meridian.example.com` |
| Viewer | `auditor@meridian.example.com` |

**Day-to-day development.** Code changes apply without rebuilding images. Run the infrastructure in Docker, and the backend and web console locally in two terminals:

```bash
cd backend && ./start.sh        # infrastructure in Docker; API, worker and beat locally
cd frontend && npm run dev      # http://localhost:3001
```

## Testing

| Check | Command |
|---|---|
| Backend tests (pytest, against a dedicated test database) | `cd backend && .venv/bin/pytest` |
| Backend lint and formatting | `cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .` |
| Frontend typecheck, lint, unit tests and build | `cd frontend && npm run typecheck && npm run lint && npm test && npm run build` |
| Security checks against a running stack | `backend/scripts/security_checks.sh` |
| Password reset checks against a running stack | `backend/scripts/password_reset_checks.sh` |

The security checks cover server-side permissions, the narrow proxy, tenant isolation, session renewal and ending, and security headers. The password reset checks follow the emailed link end to end through Mailpit.

CI runs the backend and frontend checks on every pull request.
