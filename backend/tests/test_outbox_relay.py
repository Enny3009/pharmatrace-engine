"""Outbox relay against a real RabbitMQ broker (skipped when no broker is reachable)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from kombu import Connection, Consumer, Exchange, Queue
from sqlalchemy import select

from app.core.config import settings
from app.models.organization import Organization
from app.models.outbox import OutboxEvent
from app.workers import outbox_tasks
from tests.conftest import TestingSessionLocal


def _broker_available() -> bool:
    try:
        with Connection(settings.CELERY_BROKER_URL, connect_timeout=2) as conn:
            conn.ensure_connection(max_retries=1)
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _broker_available(), reason="RabbitMQ not reachable")


async def _new_org() -> uuid.UUID:
    org_id = uuid.uuid4()
    async with TestingSessionLocal() as s:
        s.add(
            Organization(
                id=org_id,
                name="Relay Org",
                legal_name="Relay Org",
                license_number=f"R-{org_id.hex[:8]}",
                genesis_hash="0" * 64,
            )
        )
        await s.commit()
    return org_id


@pytest.mark.asyncio
async def test_relay_publishes_pending_events_and_marks_processed() -> None:
    org_id = await _new_org()
    aggregate = uuid.uuid4()
    routing_key = f"test.relay.{uuid.uuid4().hex[:8]}"

    exchange = Exchange("pharma.events", type="topic", durable=True)
    queue = Queue(
        f"q.test.{uuid.uuid4().hex[:8]}",
        exchange=exchange,
        routing_key=routing_key,
        auto_delete=True,
    )
    received: list[dict] = []

    with Connection(settings.CELERY_BROKER_URL) as conn:
        queue(conn.default_channel).declare()

        async with TestingSessionLocal() as s:
            s.add(
                OutboxEvent(
                    organization_id=org_id,
                    event_type=routing_key,
                    aggregate_type="TEST",
                    aggregate_id=aggregate,
                    payload={"hello": "world"},
                )
            )
            # A future-scheduled (backed-off) event must not be picked up yet.
            s.add(
                OutboxEvent(
                    organization_id=org_id,
                    event_type=routing_key,
                    aggregate_type="TEST",
                    aggregate_id=aggregate,
                    payload={"later": True},
                    available_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
            await s.commit()

        # The relay drains oldest-first in batches; earlier tests leave a backlog, so run it
        # until the backlog is empty (exactly what Celery Beat does every 10 s).
        for _ in range(50):
            result = await outbox_tasks._relay_outbox(TestingSessionLocal, dispatch_internal=False)
            if result["published"] == 0:
                break

        with Consumer(
            conn, queues=[queue], callbacks=[lambda body, msg: (received.append(body), msg.ack())]
        ):
            for _ in range(10):
                try:
                    conn.drain_events(timeout=1)
                except TimeoutError:
                    break

    assert {"hello": "world"}.items() <= received[0].items()
    assert len(received) == 1

    async with TestingSessionLocal() as s:
        statuses = (
            (
                await s.execute(
                    select(OutboxEvent.status)
                    .where(OutboxEvent.aggregate_id == aggregate)
                    .order_by(OutboxEvent.available_at)
                )
            )
            .scalars()
            .all()
        )
    assert statuses == ["PROCESSED", "PENDING"]
