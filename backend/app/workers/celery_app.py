# app/workers/celery_app.py
"""
Celery application: queues, dead-lettering, beat schedule, logging and metrics wiring.

Queues (all dead-letter into ``q.pharma.dlx`` via the ``pharma.dlx`` exchange):
    q.pharma.outbox         transactional outbox relay
    q.pharma.compliance     scheduled sweeps, certificates, metrics aggregation
    q.pharma.notifications  notification fan-out and delivery
    q.pharma.reports        report exports
Tasks run with ``acks_late``: a message is acknowledged only after the task finishes, and a task
that exhausts its retries is *rejected without requeue*, which RabbitMQ routes to the DLX.
"""

import os
import time


import structlog
from celery import Celery, signals
from celery.exceptions import Reject
from celery.schedules import crontab
from kombu import Exchange, Queue

from app.core.config import settings

DLX = Exchange("pharma.dlx", type="direct", durable=True)
TASKS = Exchange("pharma.direct", type="direct", durable=True)
QUEUES = ("outbox", "compliance", "notifications", "reports")


def _queue(name: str) -> Queue:
    return Queue(
        f"q.pharma.{name}",
        exchange=TASKS,
        routing_key=name,
        durable=True,
        queue_arguments={
            "x-dead-letter-exchange": "pharma.dlx",
            "x-dead-letter-routing-key": "dlx",
        },
    )


celery_app = Celery(
    "pharmatrace_workers",
    broker=settings.CELERY_BROKER_URL,
    include=[
        "app.workers.outbox_tasks",
        "app.workers.monitoring_tasks",
        "app.workers.notification_tasks",
        "app.workers.report_tasks",
        "app.workers.certificate_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_queues=[
        *(_queue(q) for q in QUEUES),
        Queue("q.pharma.dlx", exchange=DLX, routing_key="dlx", durable=True),
    ],
    task_default_queue="q.pharma.compliance",
    task_default_exchange="pharma.direct",
    task_default_routing_key="compliance",
    task_routes={
        "app.workers.outbox_tasks.*": {"queue": "q.pharma.outbox", "routing_key": "outbox"},
        "app.workers.monitoring_tasks.*": {
            "queue": "q.pharma.compliance",
            "routing_key": "compliance",
        },
        "app.workers.certificate_tasks.*": {
            "queue": "q.pharma.compliance",
            "routing_key": "compliance",
        },
        "app.workers.notification_tasks.*": {
            "queue": "q.pharma.notifications",
            "routing_key": "notifications",
        },
        "app.workers.report_tasks.*": {"queue": "q.pharma.reports", "routing_key": "reports"},
    },
    beat_schedule={
        # --- event delivery -------------------------------------------------------------
        "relay-outbox-every-10s": {
            "task": "app.workers.outbox_tasks.relay_outbox_events",
            "schedule": 10.0,
        },
        "retry-notification-deliveries-every-minute": {
            "task": "app.workers.notification_tasks.retry_due_deliveries",
            "schedule": 60.0,
        },
        "requeue-stale-report-exports-every-5-min": {
            "task": "app.workers.report_tasks.requeue_stale_exports",
            "schedule": 300.0,
        },
        # --- cold chain -----------------------------------------------------------------
        "check-temperature-excursions-every-5-min": {
            "task": "app.workers.monitoring_tasks.check_temperature_excursions",
            "schedule": 300.0,
        },
        # --- inventory & approvals ------------------------------------------------------
        "sweep-expiring-batches-hourly": {
            "task": "app.workers.monitoring_tasks.sweep_expiring_batches",
            "schedule": crontab(minute=15),
        },
        "check-low-stock-hourly": {
            "task": "app.workers.monitoring_tasks.check_low_stock",
            "schedule": crontab(minute=45),
        },
        "remind-pending-approvals-hourly": {
            "task": "app.workers.monitoring_tasks.remind_pending_approvals",
            "schedule": crontab(minute=5),
        },
        # --- integrity & reporting ------------------------------------------------------
        "verify-audit-hash-chain-daily": {
            "task": "app.workers.monitoring_tasks.verify_audit_hash_chains",
            "schedule": crontab(hour=2, minute=0),
        },
        "aggregate-compliance-metrics-nightly": {
            "task": "app.workers.monitoring_tasks.aggregate_compliance_metrics",
            "schedule": crontab(hour=1, minute=0),
        },
        "weekly-compliance-summary": {
            "task": "app.workers.monitoring_tasks.weekly_compliance_summary",
            "schedule": crontab(hour=7, minute=0, day_of_week="mon"),
        },
        "cleanup-idempotency-keys-daily": {
            "task": "app.workers.monitoring_tasks.cleanup_expired_idempotency_keys",
            "schedule": crontab(hour=3, minute=30),
        },
    },
)


def run_with_dlq(task, fn, *args):  # noqa: ANN001, ANN002, ANN201
    """
    Executes ``fn`` with exponential-backoff retries; once retries are exhausted the message is
    rejected (no requeue) so RabbitMQ dead-letters it to ``q.pharma.dlx`` for inspection/replay.
    """
    try:
        return fn(*args)
    except Reject:
        raise
    except Exception as exc:
        if task.request.retries < (task.max_retries or 0):
            raise task.retry(
                exc=exc, countdown=min(2 ** (task.request.retries + 1) * 5, 600)
            ) from exc
        structlog.get_logger("celery").error("task.dead_lettered", task=task.name, error=str(exc))
        raise Reject(str(exc), requeue=False) from exc


# ------------------------------------------------------------------ logging & metrics
@signals.setup_logging.connect
def _setup_logging(**_: object) -> None:
    from app.core.logging import configure_logging

    configure_logging()


@signals.worker_process_shutdown.connect
def _mark_process_dead(pid: int | None = None, **_: object) -> None:
    """Lets prometheus_client drop live gauges of exited prefork children (multiprocess mode)."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(pid or os.getpid())


@signals.worker_ready.connect
def _start_metrics_server(**_: object) -> None:
    from app.core.metrics import start_worker_metrics_server

    try:
        start_worker_metrics_server(settings.WORKER_METRICS_PORT)
    except OSError:  # e.g. a second worker on the same host
        structlog.get_logger("celery").warning(
            "metrics.port_in_use", port=settings.WORKER_METRICS_PORT
        )


_started: dict[str, float] = {}


@signals.task_prerun.connect
def _task_prerun(task_id: str, task, **_: object) -> None:  # noqa: ANN001
    _started[task_id] = time.perf_counter()
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(task=task.name, task_id=task_id)


@signals.task_postrun.connect
def _task_postrun(task_id: str, task, state: str | None = None, **_: object) -> None:  # noqa: ANN001
    from app.core.metrics import CELERY_TASK_DURATION, CELERY_TASKS

    started = _started.pop(task_id, None)
    if started is not None:
        CELERY_TASK_DURATION.labels(task=task.name).observe(time.perf_counter() - started)
    CELERY_TASKS.labels(task=task.name, state=state or "UNKNOWN").inc()
    structlog.contextvars.clear_contextvars()


@signals.task_failure.connect
def _task_failure(sender=None, **_: object) -> None:  # noqa: ANN001
    from app.core.metrics import CELERY_TASK_FAILURES

    CELERY_TASK_FAILURES.labels(task=getattr(sender, "name", "unknown")).inc()
