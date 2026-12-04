"""Operations: inspect and replay dead-lettered outbox events."""

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError
from app.models.outbox import OutboxEvent
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/ops", tags=["Operations"])


class OutboxEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    aggregate_type: str
    aggregate_id: uuid.UUID
    payload: dict[str, Any]
    status: str
    attempts: int
    last_error: str | None
    available_at: datetime
    created_at: datetime
    processed_at: datetime | None


class OutboxStats(BaseModel):
    by_status: dict[str, int]
    oldest_pending_seconds: int | None


@router.get(
    "/dlq",
    response_model=PaginatedResponse[OutboxEventRead],
    summary="Dead-lettered (FAILED) outbox events",
)
async def list_dead_letters(
    event_type: str | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("ops.manage"),
) -> PaginatedResponse[OutboxEventRead]:
    stmt = select(OutboxEvent).where(
        OutboxEvent.organization_id == current_user.organization_id, OutboxEvent.status == "FAILED"
    )
    if event_type:
        stmt = stmt.where(OutboxEvent.event_type == event_type)
    return await paginate(
        db,
        stmt,
        params,
        OutboxEventRead,
        sortable={"created_at": OutboxEvent.created_at},
        default_sort=OutboxEvent.created_at,
    )


@router.post(
    "/dlq/{event_id}/replay",
    response_model=OutboxEventRead,
    summary="Re-queue a dead-lettered event",
)
async def replay_dead_letter(
    event_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("ops.manage"),
) -> OutboxEvent:
    event = await get_owned(
        db, OutboxEvent, event_id, current_user.organization_id, label="Outbox event", lock=True
    )
    if event.status != "FAILED":
        raise DomainError(
            f"Only FAILED events can be replayed (current: {event.status}).",
            code="NOT_DEAD_LETTERED",
            status_code=409,
        )
    previous_error = event.last_error
    event.status = "PENDING"
    event.attempts = 0
    event.available_at = datetime.now(UTC)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="OUTBOX_EVENT_REPLAYED",
        entity_type="OUTBOX_EVENT",
        entity_id=event.id,
        old_values={"status": "FAILED", "last_error": previous_error},
        new_values={"status": "PENDING"},
    )
    await db.commit()
    await db.refresh(event)
    return event


@router.post("/dlq/replay-all", summary="Re-queue every dead-lettered event of a type")
async def replay_all(
    event_type: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("ops.manage"),
) -> dict[str, int]:
    events = (
        (
            await db.execute(
                select(OutboxEvent)
                .where(
                    OutboxEvent.organization_id == current_user.organization_id,
                    OutboxEvent.status == "FAILED",
                    OutboxEvent.event_type == event_type,
                )
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    now = datetime.now(UTC)
    for event in events:
        event.status, event.attempts, event.available_at = "PENDING", 0, now
    if events:
        await LedgerService.record(
            db,
            organization_id=current_user.organization_id,
            user_id=current_user.id,
            action="OUTBOX_EVENTS_BULK_REPLAYED",
            entity_type="OUTBOX_EVENT",
            entity_id=events[0].id,
            old_values=None,
            new_values={"event_type": event_type, "count": len(events)},
        )
    await db.commit()
    return {"replayed": len(events)}


@router.get("/outbox/stats", response_model=OutboxStats, summary="Outbox backlog health")
async def outbox_stats(
    db: AsyncSession = Depends(get_db), current_user: User = require("ops.manage")
) -> OutboxStats:
    org = current_user.organization_id
    rows = (
        await db.execute(
            select(OutboxEvent.status, func.count())
            .where(OutboxEvent.organization_id == org)
            .group_by(OutboxEvent.status)
        )
    ).all()
    oldest = (
        await db.execute(
            select(func.min(OutboxEvent.created_at)).where(
                OutboxEvent.organization_id == org, OutboxEvent.status == "PENDING"
            )
        )
    ).scalar_one()
    return OutboxStats(
        by_status={status: count for status, count in rows},
        oldest_pending_seconds=int((datetime.now(UTC) - oldest).total_seconds())
        if oldest
        else None,
    )
