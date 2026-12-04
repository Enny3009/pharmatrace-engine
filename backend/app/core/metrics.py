"""
Prometheus instrumentation.

* HTTP metrics are recorded per *route template* (``/batches/{id}``), never the raw path, so
  label cardinality stays bounded.
* Business counters are driven by domain events and only incremented **after the database
  transaction commits** (SQLAlchemy ``after_commit`` hook) - a rolled-back stock issue never
  shows up on a dashboard.
* Celery workers run prefork child processes, so they use prometheus_client multiprocess mode
  (``PROMETHEUS_MULTIPROC_DIR``) and expose an aggregated endpoint on ``WORKER_METRICS_PORT``.
"""

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
    start_http_server,
)
from sqlalchemy import event
from sqlalchemy.orm import Session

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
DOMAIN_EVENTS = Counter("domain_events_total", "Committed domain events", ["event_type"])
INVENTORY_MOVEMENTS = Counter("inventory_movements_total", "Committed stock movements", ["kind"])
INVENTORY_ADJUSTMENTS = Counter("inventory_adjustments_total", "Executed inventory adjustments")
TEMPERATURE_EXCURSIONS = Counter(
    "temperature_excursions_total", "Opened temperature excursions", ["severity"]
)
COMPLIANCE_INCIDENTS = Counter(
    "compliance_incidents_total", "Opened compliance incidents", ["source"]
)
CELERY_TASKS = Counter("celery_tasks_total", "Celery task executions", ["task", "state"])
CELERY_TASK_FAILURES = Counter("celery_task_failures_total", "Failed Celery tasks", ["task"])
CELERY_TASK_DURATION = Histogram("celery_task_duration_seconds", "Celery task duration", ["task"])
NOTIFICATION_DELIVERIES = Counter(
    "notification_deliveries_total", "Notification delivery attempts", ["channel", "status"]
)
NOTIFICATION_FAILURES = Counter(
    "notification_failures_total", "Failed notification deliveries", ["channel"]
)
OUTBOX_RELAYED = Counter("outbox_events_relayed_total", "Outbox relay results", ["result"])
OUTBOX_BACKLOG = Gauge(
    "outbox_backlog", "Pending outbox events at last relay run", multiprocess_mode="max"
)
RATE_LIMITED = Counter(
    "rate_limited_requests_total", "Requests rejected by rate limiting", ["policy"]
)
AUDIT_CHAIN_CHECKS = Counter(
    "audit_chain_verifications_total", "Audit hash-chain verifications", ["result"]
)


def _apply(event_type: str, payload: dict) -> None:
    DOMAIN_EVENTS.labels(event_type=event_type).inc()
    if event_type in (
        "inventory.issued",
        "inventory.returned",
        "inventory.transferred",
        "inventory.written_off",
    ):
        INVENTORY_MOVEMENTS.labels(kind=event_type.split(".", 1)[1]).inc()
    elif event_type == "inventory.adjusted":
        INVENTORY_ADJUSTMENTS.inc()
        INVENTORY_MOVEMENTS.labels(kind="adjusted").inc()
    elif event_type == "goods_receipt.accepted":
        INVENTORY_MOVEMENTS.labels(kind="received").inc()
    elif event_type == "temperature.excursion_detected":
        TEMPERATURE_EXCURSIONS.labels(severity=str(payload.get("severity", "UNKNOWN"))).inc()
    elif event_type == "temperature.excursion":
        COMPLIANCE_INCIDENTS.labels(source="cold_chain").inc()
    elif event_type == "compliance.incident_created":
        COMPLIANCE_INCIDENTS.labels(source="manual").inc()


def record_on_commit(session: Session, event_type: str, payload: dict) -> None:
    session.info.setdefault("pending_metrics", []).append((event_type, payload))


@event.listens_for(Session, "after_commit")
def _flush_metrics(session: Session) -> None:
    for event_type, payload in session.info.pop("pending_metrics", []):
        _apply(event_type, payload)


@event.listens_for(Session, "after_rollback")
def _drop_metrics(session: Session) -> None:
    session.info.pop("pending_metrics", None)


def render_latest() -> tuple[bytes, str]:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST


def start_worker_metrics_server(port: int) -> None:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        start_http_server(port, registry=registry)
    else:
        start_http_server(port)
