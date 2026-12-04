"""
Transactional Outbox relayer.

Polls ``outbox_events`` with ``SELECT ... FOR UPDATE SKIP LOCKED`` (so N relayer workers can run
in parallel without double-publishing), publishes each event to the ``pharma.events`` topic
exchange with publisher confirms, and only then marks it PROCESSED.

Delivery semantics: at-least-once. Consumers de-duplicate on the event ``id`` header.
Failures back off exponentially (2^attempts seconds, capped at 15 min); after
``MAX_ATTEMPTS`` the event is parked as FAILED and appears in the ops dead-letter view.
"""

import asyncio
from datetime import UTC, datetime, timedelta

from kombu import Connection, Exchange, Producer
from sqlalchemy import func, or_, select

from app.core import database as db_module
from app.core.config import settings
from app.core.metrics import OUTBOX_BACKLOG, OUTBOX_RELAYED
from app.models.outbox import OutboxEvent
from app.workers.celery_app import celery_app

EVENTS_EXCHANGE = Exchange("pharma.events", type="topic", durable=True)
BATCH_SIZE = 100
MAX_ATTEMPTS = 8
MAX_BACKOFF_SECONDS = 900


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(2**attempts, MAX_BACKOFF_SECONDS))


def _dispatch_internal(ev: OutboxEvent) -> None:
    """
    In-process subscribers of committed domain events. The event is only marked PROCESSED after
    both the external publish and these dispatches succeed (at-least-once; handlers are idempotent).
    """
    from app.services.notification_service import RULES

    if ev.event_type in RULES:
        celery_app.send_task(
            "app.workers.notification_tasks.handle_event",
            args=[str(ev.id)],
            queue="q.pharma.notifications",
            routing_key="notifications",
        )
    if ev.event_type == "batch.released":
        celery_app.send_task(
            "app.workers.certificate_tasks.issue_certificate",
            args=[str(ev.id)],
            queue="q.pharma.compliance",
            routing_key="compliance",
        )


async def _relay_outbox(session_factory=None, *, dispatch_internal: bool = True) -> dict[str, int]:  # noqa: ANN001
    now = datetime.now(UTC)
    published = failed = 0
    factory = session_factory or db_module.worker_sessionmaker()

    async with factory() as session:
        events = (
            (
                await session.execute(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.status == "PENDING",
                        or_(OutboxEvent.available_at.is_(None), OutboxEvent.available_at <= now),
                    )
                    .order_by(OutboxEvent.created_at.asc())
                    .limit(BATCH_SIZE)
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        if not events:
            return {"published": 0, "failed": 0}

        try:
            conn = Connection(
                settings.CELERY_BROKER_URL,
                connect_timeout=5,
                transport_options={"confirm_publish": True},  # broker ACK before PROCESSED
            )
            conn.ensure_connection(max_retries=1)
        except Exception as exc:  # broker down: back off every claimed event
            for ev in events:
                ev.attempts += 1
                ev.last_error = f"broker unavailable: {type(exc).__name__}: {exc}"[:2000]
                ev.available_at = now + _backoff(ev.attempts)
            await session.commit()
            return {"published": 0, "failed": len(events)}

        with conn:
            producer = Producer(conn, exchange=EVENTS_EXCHANGE)
            for ev in events:
                try:
                    producer.publish(
                        ev.payload,
                        routing_key=ev.event_type.lower(),
                        declare=[EVENTS_EXCHANGE],
                        serializer="json",
                        delivery_mode=2,  # persistent
                        message_id=str(ev.id),
                        headers={
                            "event_id": str(ev.id),
                            "event_type": ev.event_type,
                            "organization_id": str(ev.organization_id),
                            "aggregate_type": ev.aggregate_type,
                            "aggregate_id": str(ev.aggregate_id),
                        },
                        retry=False,
                    )
                    if dispatch_internal:
                        _dispatch_internal(ev)
                    ev.status = "PROCESSED"
                    ev.processed_at = datetime.now(UTC)
                    ev.last_error = None
                    published += 1
                except Exception as exc:  # noqa: BLE001 - record and back off
                    ev.attempts += 1
                    ev.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                    if ev.attempts >= MAX_ATTEMPTS:
                        ev.status = "FAILED"
                    else:
                        ev.available_at = now + _backoff(ev.attempts)
                    failed += 1

        await session.commit()
        backlog = (
            await session.execute(
                select(func.count()).select_from(OutboxEvent).where(OutboxEvent.status == "PENDING")
            )
        ).scalar_one()

    OUTBOX_RELAYED.labels(result="published").inc(published)
    OUTBOX_RELAYED.labels(result="failed").inc(failed)
    OUTBOX_BACKLOG.set(backlog)
    return {"published": published, "failed": failed}


@celery_app.task(name="app.workers.outbox_tasks.relay_outbox_events", ignore_result=True)
def relay_outbox_events() -> dict[str, int]:
    return asyncio.run(_relay_outbox())
