"""Asynchronous Certificate of Analysis issuance, triggered by the ``batch.released`` event."""

import asyncio
import uuid

from sqlalchemy import select

from app.core import database as db_module
from app.models.outbox import OutboxEvent
from app.services.certificate_service import CertificateService
from app.workers.celery_app import celery_app, run_with_dlq


async def _issue_for_event(event_id: uuid.UUID, session_factory=None) -> str:  # noqa: ANN001
    factory = session_factory or db_module.worker_sessionmaker()
    async with factory() as session:
        event = (
            await session.execute(select(OutboxEvent).where(OutboxEvent.id == event_id))
        ).scalar_one_or_none()
        if event is None:
            return "skipped"
        cert = await CertificateService.issue(session, event.organization_id, event.aggregate_id)
        await session.commit()
        return cert.sha256


@celery_app.task(name="app.workers.certificate_tasks.issue_certificate", bind=True, max_retries=5)
def issue_certificate(self, event_id: str) -> str:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(_issue_for_event(uuid.UUID(event_id))))
