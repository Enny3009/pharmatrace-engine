# PharmaTrace Enterprise Ledger

PharmaTrace is a pharmaceutical supply chain and inventory ledger designed around FDA 21 CFR Part 11 and EU GMP Annex 11 data-integrity controls (electronic signatures, re-authentication, tamper-evident audit trail). Designed for biopharmaceutical manufacturers and cGMP distribution networks, this backend engine guarantees strict data integrity, handles concurrent stock allocations, and maintains an immutable cryptographic audit trail.

## Core Architecture

This platform diverges from standard CRUD applications by implementing enterprise-grade state management, transactionality, and asynchronous background processing.

* **Primary Runtime:** Python 3.12+ / FastAPI
* **ACID Ledger:** PostgreSQL 16
* **Concurrency & Caching:** Redis 7.2
* **Asynchronous Workers:** Celery 5.4 / RabbitMQ 3.13
* **WORM Storage:** MinIO (S3-compatible)

## Technical Highlights

### 1. Two-Tier Concurrency Lock Engine
Pharmaceutical inventory operations cannot tolerate race conditions. Stock issuance implements a two-tier locking mechanism to completely eliminate negative balance anomalies under high-throughput concurrent requests.
* **Tier 1:** Distributed `SET NX EX` locks via Redis serialize incoming worker requests.
* **Tier 2:** PostgreSQL `SELECT ... FOR UPDATE` row-level locks guarantee atomic balance deduction.
* **Tier 3:** Optimistic concurrency counters reject stale states.

### 2. FDA 21 CFR Part 11 Electronic Signatures & Cryptographic Audit Ledger (ALCOA+)
Every critical operation requires dual-factor re-authentication. State mutations are appended to an immutable `audit_ledger`.
* **Hash Chaining:** Each row computes an SHA-256 digest binding the snapshot payload, the user, the timestamp, and the `previous_hash`.
* **Tamper Detection:** A dedicated integrity verification endpoint recalculates the entire chain from the organization's Genesis Hash to detect direct database manipulation.
* **Separation of Duties (SoD):** Hardcoded RBAC constraints prevent self-approval (e.g., a user cannot approve their own inventory adjustment or purchase order).

### 3. Transactional Outbox Pattern
Domain events are guaranteed at-least-once delivery to the RabbitMQ broker without dual-write inconsistencies.
* Events are committed to an `outbox_events` table within the same ACID PostgreSQL transaction as the primary mutation.
* A Celery polling worker uses `SELECT ... FOR UPDATE SKIP LOCKED` to efficiently relay events to downstream subscribers.

### 4. Idempotency & Resiliency
All mutation endpoints (`POST`, `PATCH`) enforce idempotency.
* Requests supply an `Idempotency-Key` header.
* Responses are cached in PostgreSQL/Redis. Duplicate requests bypass execution and return the cached `response_body` and `status_code`, preventing double-charging or duplicate inventory deduction during network retries.

### 5. Automated Compliance & FEFO Operations
* **FEFO Allocation Engine:** Queries resolve available stock dynamically sorted by nearest `expiry_date` ascending and `quantity_available` descending, bypassing quarantined or recalled lots.
* **Cold-Chain Excursions:** IoT temperature ingestions automatically quarantine physical storage locations and trigger compliance incidents if thresholds are breached for >15 minutes or exceed a critical delta.
* **Celery Beat Sweeps:** Scheduled background workers execute 30-day expiry sweeps, notifying QA officers of approaching deadlines.

## Repository Layout

```
pharmatrace/
├── backend/             FastAPI API, Celery workers, migrations, tests, Dockerfiles, monitoring config
│   ├── app/             application code
│   ├── migrations/      Alembic migrations
│   ├── tests/           pytest suite
│   ├── docker/          API and worker images
│   └── observability/   Prometheus + Grafana provisioning
├── frontend/            Next.js web console (App Router, TypeScript, typed API client)
├── docs/                test guides: MANUAL_TEST_GUIDE.md (API) and FRONTEND_TEST_GUIDE.md (web console)
└── docker-compose.yml   runs the whole stack (infrastructure, backend and web console)
```

## Local Development Setup

1. **Clone and configure the environment:**
   ```bash
   git clone https://github.com/Enny3009/pharmatrace-engine.git pharmatrace
   cd pharmatrace
   cp backend/.env.example backend/.env
   ln -s backend/.env .env          # docker compose reads its ${VARIABLES} from ./.env
   ```

2. **Start everything** (Postgres, Redis, RabbitMQ, MinIO, Mailpit, API, workers, web console):
   ```bash
   docker compose up -d --build
   ```
   Web console: http://localhost:3001 · API docs: http://localhost:8000/api/v1/docs

   **Or, for day-to-day development** (code changes apply without rebuilding images), run the
   backend from its virtualenv and the web console with the Next.js dev server, in two terminals:
   ```bash
   cd backend && chmod +x start.sh && ./start.sh   # infrastructure in Docker; API, worker, beat locally
   cd frontend && npm run dev                      # http://localhost:3001 (uses frontend/.env.local)
   ```
   Logs go to `backend/logs/backend.log` (every backend process, tagged `[api]`, `[worker]`,
   `[beat]`, `[setup]`) and `frontend/logs/dev.log`. `./start.sh stop | restart | status | logs`
   manage the backend; `./start.sh -d` starts it in the background.

3. **Demo data** (optional): a separate demo organization with data in every workflow state, created through the API:
   ```bash
   cd backend && .venv/bin/python scripts/seed_demo.py
   ```
   Sign in as `owner@meridian.example.com` / `PharmaDemo2026!` (logins for every role are printed at the end and listed in `docs/FRONTEND_TEST_GUIDE.md`, section 0.3).

4. **Backend tests** (from `backend/`):
   ```bash
   cd backend
   python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
   .venv/bin/pytest -v
   ```

5. **Frontend checks** (from `frontend/`):
   ```bash
   cd frontend
   npm ci
   npm run typecheck && npm run lint && npm test && npm run build
   ```