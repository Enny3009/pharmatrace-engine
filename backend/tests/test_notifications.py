import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import Text, cast, func, select

from app.core.config import settings
from app.integrations.notifications import DeliveryError
from app.models.notification import Notification, NotificationDelivery
from app.models.outbox import OutboxEvent
from app.models.user import User
from app.workers import notification_tasks
from tests.conftest import TestingSessionLocal, login
from tests.factories import make_stock, make_supplier


async def _event(org: uuid.UUID, event_type: str) -> OutboxEvent:
    async with TestingSessionLocal() as s:
        return (
            await s.execute(
                select(OutboxEvent)
                .where(OutboxEvent.organization_id == org, OutboxEvent.event_type == event_type)
                .order_by(OutboxEvent.created_at.desc())
                .limit(1)
            )
        ).scalar_one()


@pytest.mark.asyncio
async def test_approval_request_notifies_deciders_not_requester(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    async with TestingSessionLocal() as s:  # give the QA officer an email + phone for channels
        qa = (await s.execute(select(User).where(User.id == ctx["qa_id"]))).scalar_one()
        qa.phone = "+4915112345678"
        await s.commit()

    stock = await make_stock(org)
    supplier = await make_supplier(org)
    admin = await login(client, ctx["admin_email"], ctx["password"])
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier),
            "po_number": "PO-NOTIFY-1",
            "items": [
                {"product_id": str(stock.product_id), "ordered_quantity": "1", "unit_cost": "1.00"}
            ],
        },
        headers=admin,
    )
    await client.post(f"/purchase-orders/{po.json()['id']}/submit", headers=admin)

    event = await _event(org, "approval.requested")
    deliveries = await notification_tasks._handle_event(event.id, TestingSessionLocal)
    again = await notification_tasks._handle_event(event.id, TestingSessionLocal)
    assert again == []  # idempotent: dedupe key prevents duplicates on redelivery

    async with TestingSessionLocal() as s:
        recipients = set(
            (
                await s.execute(
                    select(Notification.user_id).where(Notification.organization_id == org)
                )
            ).scalars()
        )
    assert ctx["qa_id"] in recipients  # holds purchase_order.approve
    assert (
        ctx["manager_id"] not in recipients
    )  # INVENTORY_MANAGER cannot approve POs, so is not asked
    assert ctx["admin_id"] not in recipients  # requester never asked to approve their own PO

    for delivery_id in deliveries:
        assert await notification_tasks._send(uuid.UUID(delivery_id), TestingSessionLocal) == "SENT"

    qa_headers = await login(client, ctx["qa_email"], ctx["password"])
    unread = (await client.get("/notifications/unread/count", headers=qa_headers)).json()
    assert unread["unread"] == 1


@pytest.mark.asyncio
@pytest.mark.usefixtures("client")
async def test_delivery_retries_then_dead_letters(
    test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = test_auth_context
    async with TestingSessionLocal() as s:
        n = Notification(
            organization_id=ctx["organization_id"],
            user_id=ctx["qa_id"],
            type="TEST",
            title="t",
            message="m",
            severity="LOW",
        )
        s.add(n)
        await s.flush()
        d = NotificationDelivery(
            notification_id=n.id,
            channel="EMAIL",
            recipient="qa@example.com",
            subject="s",
            body={"text": "x"},
        )
        s.add(d)
        await s.commit()
        delivery_id = d.id

    class Flaky:
        def send(self, **_: object) -> None:
            raise DeliveryError("SMTP 421 try later")

    monkeypatch.setattr(notification_tasks, "email_provider", lambda: Flaky())
    statuses = [
        await notification_tasks._send(delivery_id, TestingSessionLocal)
        for _ in range(settings.NOTIFICATION_MAX_ATTEMPTS)
    ]
    assert statuses[:-1] == ["FAILED"] * (settings.NOTIFICATION_MAX_ATTEMPTS - 1)
    assert statuses[-1] == "DEAD"
    async with TestingSessionLocal() as s:
        row = (
            await s.execute(
                select(NotificationDelivery).where(NotificationDelivery.id == delivery_id)
            )
        ).scalar_one()
    assert row.attempts == settings.NOTIFICATION_MAX_ATTEMPTS and row.next_attempt_at is None
    assert "421" in row.error_message


@pytest.mark.asyncio
async def test_password_reset_token_is_never_persisted(
    client: AsyncClient, test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = test_auth_context
    monkeypatch.setattr(settings, "EXPOSE_DEBUG_TOKENS", True)
    res = await client.post("/auth/forgot-password", json={"email": ctx["warehouse_email"]})
    token = res.json()["debug_reset_token"]
    assert token
    async with TestingSessionLocal() as s:
        leaked = (
            await s.execute(
                select(func.count())
                .select_from(OutboxEvent)
                .where(cast(OutboxEvent.payload, Text).contains(token))
            )
        ).scalar_one()
    assert leaked == 0

    sent: list[dict] = []

    class Capture:
        def send(self, **kwargs: object) -> object:
            sent.append(kwargs)
            from app.integrations.notifications import SentMessage

            return SentMessage(provider_message_id="test")

    monkeypatch.setattr(notification_tasks, "email_provider", lambda: Capture())
    monkeypatch.setattr(
        notification_tasks.db_module, "worker_sessionmaker", lambda: TestingSessionLocal
    )
    assert await notification_tasks._reset_email(token) == "sent"
    assert token in str(sent[0]["text"]) and sent[0]["to"] == ctx["warehouse_email"]
