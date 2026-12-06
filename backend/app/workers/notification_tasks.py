"""
Notification workers.

* ``handle_event``   - turns one outbox event into notifications + deliveries (idempotent via dedupe keys)
* ``send_delivery``  - sends one email/SMS through the configured provider, with exponential back-off;
                       permanent failures (bad recipient) are not retried; exhausted ones become DEAD
* ``retry_due_deliveries`` - beat sweep re-queuing deliveries whose back-off has elapsed
* ``send_password_reset_email`` - transactional email; the raw token only lives in this task message
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select

from app.core import database as db_module
from app.core.config import settings
from app.core.metrics import NOTIFICATION_DELIVERIES
from app.integrations.notifications import DeliveryError, email_provider, sms_provider
from app.models.notification import NotificationDelivery
from app.models.organization import Organization
from app.models.outbox import OutboxEvent
from app.services.auth_service import AuthService
from app.services.notification_service import RULES, fan_out
from app.workers.celery_app import celery_app

log = structlog.get_logger("notifications")
QUEUE = "q.pharma.notifications"


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(30 * 2 ** (attempts - 1), 3600))


async def _handle_event(event_id: uuid.UUID, session_factory=None) -> list[str]:  # noqa: ANN001
    factory = session_factory or db_module.worker_sessionmaker()
    async with factory() as session:
        event = (
            await session.execute(select(OutboxEvent).where(OutboxEvent.id == event_id))
        ).scalar_one_or_none()
        if event is None or event.event_type not in RULES:
            return []
        payload = {**event.payload, "event_id": str(event.id)}
        ids = await fan_out(session, event.organization_id, event.event_type, payload)
        await session.commit()
    return [str(i) for i in ids]


@celery_app.task(name="app.workers.notification_tasks.handle_event", acks_late=True, max_retries=5)
def handle_event(event_id: str) -> int:
    delivery_ids = asyncio.run(_handle_event(uuid.UUID(event_id)))
    for delivery_id in delivery_ids:
        send_delivery.apply_async(args=[delivery_id], queue=QUEUE)
    return len(delivery_ids)


async def _send(delivery_id: uuid.UUID, session_factory=None) -> str:  # noqa: ANN001
    factory = session_factory or db_module.worker_sessionmaker()
    async with factory() as session:
        delivery = (
            await session.execute(
                select(NotificationDelivery)
                .where(NotificationDelivery.id == delivery_id)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if delivery is None or delivery.status in ("SENT", "DEAD"):
            return "skipped"

        now = datetime.now(UTC)
        delivery.attempts += 1
        delivery.last_attempt_at = now
        body = delivery.body or {}
        try:
            if delivery.channel == "EMAIL":
                sent = email_provider().send(
                    to=delivery.recipient,
                    subject=delivery.subject or "PharmaTrace notification",
                    text=body.get("text", ""),
                    html=body.get("html"),
                )
            elif delivery.channel == "SMS":
                sent = sms_provider().send(to=delivery.recipient, text=body.get("text", ""))
            else:
                raise DeliveryError(f"Unsupported channel {delivery.channel}", permanent=True)
            delivery.status = "SENT"
            delivery.sent_at = now
            delivery.provider_message_id = sent.provider_message_id
            delivery.error_message = None
            delivery.next_attempt_at = None
        except DeliveryError as exc:
            delivery.error_message = str(exc)[:2000]
            exhausted = exc.permanent or delivery.attempts >= settings.NOTIFICATION_MAX_ATTEMPTS
            delivery.status = "DEAD" if exhausted else "FAILED"
            delivery.next_attempt_at = None if exhausted else now + _backoff(delivery.attempts)
            log.warning(
                "notification.delivery_failed",
                delivery_id=str(delivery.id),
                channel=delivery.channel,
                error=str(exc),
                final=exhausted,
            )
        NOTIFICATION_DELIVERIES.labels(channel=delivery.channel, status=delivery.status).inc()
        await session.commit()
        return delivery.status


@celery_app.task(name="app.workers.notification_tasks.send_delivery", acks_late=True)
def send_delivery(delivery_id: str) -> str:
    return asyncio.run(_send(uuid.UUID(delivery_id)))


async def _due_deliveries() -> list[str]:
    async with db_module.worker_sessionmaker()() as session:
        ids = (
            (
                await session.execute(
                    select(NotificationDelivery.id)
                    .where(
                        NotificationDelivery.status.in_(("PENDING", "FAILED")),
                        NotificationDelivery.next_attempt_at <= datetime.now(UTC),
                    )
                    .limit(500)
                )
            )
            .scalars()
            .all()
        )
    return [str(i) for i in ids]


@celery_app.task(name="app.workers.notification_tasks.retry_due_deliveries")
def retry_due_deliveries() -> int:
    ids = asyncio.run(_due_deliveries())
    for delivery_id in ids:
        send_delivery.apply_async(args=[delivery_id], queue=QUEUE)
    return len(ids)


async def _reset_email(raw_token: str) -> str:
    async with db_module.worker_sessionmaker()() as session:
        user = await AuthService.reset_recipient(session, raw_token)
    if user is None:
        return "skipped"
    link = f"{settings.FRONTEND_URL}/reset-password?token={raw_token}"
    minutes = settings.PASSWORD_RESET_TOKEN_MINUTES
    email_provider().send(
        to=user.email,
        subject="Reset your PharmaTrace password",
        text=(
            f"Hello {user.first_name},\n\nUse this link within {minutes} minutes to reset your password:\n{link}\n\n"
            "If you did not request this, ignore this email; your password is unchanged."
        ),
        html=(
            f"<p>Hello {user.first_name},</p><p>Use this link within {minutes} minutes to reset your password:</p>"
            f"<p><a href='{link}'>Reset password</a></p><p>If you did not request this, ignore this email.</p>"
        ),
    )
    return "sent"


async def _invite_email(raw_token: str, inviter_name: str) -> str:
    async with db_module.worker_sessionmaker()() as session:
        user = await AuthService.reset_recipient(session, raw_token)
        if user is None:
            return "skipped"
        org = await session.get(Organization, user.organization_id)
    link = f"{settings.FRONTEND_URL}/reset-password?token={raw_token}&invite=1"
    hours = settings.INVITE_TOKEN_HOURS
    org_name = org.name if org else "your organization"
    email_provider().send(
        to=user.email,
        subject=f"You're invited to {org_name} on PharmaTrace",
        text=(
            f"Hello {user.first_name},\n\n{inviter_name} has invited you to {org_name} on "
            f"PharmaTrace.\nSet your password within {hours} hours to activate your account:\n"
            f"{link}\n\nIf you were not expecting this, you can ignore this email."
        ),
        html=(
            f"<p>Hello {user.first_name},</p><p>{inviter_name} has invited you to "
            f"<b>{org_name}</b> on PharmaTrace.</p><p>Set your password within {hours} hours "
            f"to activate your account:</p><p><a href='{link}'>Set your password</a></p>"
            "<p>If you were not expecting this, ignore this email.</p>"
        ),
    )
    return "sent"


@celery_app.task(
    name="app.workers.notification_tasks.send_invite_email",
    autoretry_for=(DeliveryError,),
    retry_backoff=True,
    max_retries=4,
)
def send_invite_email(raw_token: str, inviter_name: str) -> str:
    return asyncio.run(_invite_email(raw_token, inviter_name))


@celery_app.task(
    name="app.workers.notification_tasks.send_password_reset_email",
    autoretry_for=(DeliveryError,),
    retry_backoff=True,
    max_retries=4,
)
def send_password_reset_email(raw_token: str) -> str:
    return asyncio.run(_reset_email(raw_token))
