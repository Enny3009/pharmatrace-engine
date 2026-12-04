"""
Single entry point for recording a state change.

Every business mutation calls ``LedgerService.record`` *inside the same transaction*
as the change itself, which appends:

1. a SHA-256 hash-chained row to ``audit_ledger`` (ALCOA+ / 21 CFR Part 11 audit trail), and
2. a domain event to ``outbox_events`` (Transactional Outbox) when ``event_type`` is given.

Because both rows commit or roll back together with the business data, the audit trail can
never miss a change and downstream consumers can never see an event for a rolled-back change.
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import request_id_ctx
from app.core.metrics import record_on_commit
from app.models.audit import AuditLedger
from app.models.outbox import OutboxEvent
from app.services.audit_service import AuditService


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


class LedgerService:
    @staticmethod
    async def emit_event(
        db: AsyncSession,
        *,
        organization_id: uuid.UUID,
        event_type: str,
        aggregate_type: str,
        aggregate_id: uuid.UUID,
        payload: dict[str, Any],
    ) -> OutboxEvent:
        event = OutboxEvent(
            organization_id=organization_id,
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=_jsonable(
                {
                    **payload,
                    "event_type": event_type,
                    "aggregate_type": aggregate_type,
                    "aggregate_id": aggregate_id,
                    "organization_id": organization_id,
                    "request_id": request_id_ctx.get() or None,
                }
            ),
            status="PENDING",
        )
        db.add(event)
        record_on_commit(db.sync_session, event_type, event.payload)
        return event

    @classmethod
    async def record(
        cls,
        db: AsyncSession,
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID | None,
        action: str,
        entity_type: str,
        entity_id: uuid.UUID,
        old_values: dict[str, Any] | None,
        new_values: dict[str, Any],
        event_type: str | None = None,
        event_payload: dict[str, Any] | None = None,
    ) -> AuditLedger:
        entry = await AuditService.append_audit_entry(
            db=db,
            organization_id=organization_id,
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            old_values=_jsonable(old_values) if old_values is not None else None,
            new_values=_jsonable(new_values),
            request_id=request_id_ctx.get() or None,
        )
        if event_type:
            await cls.emit_event(
                db,
                organization_id=organization_id,
                event_type=event_type,
                aggregate_type=entity_type,
                aggregate_id=entity_id,
                payload={"actor_id": user_id, **(event_payload or new_values)},
            )
        return entry
