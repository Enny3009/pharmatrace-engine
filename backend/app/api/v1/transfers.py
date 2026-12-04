import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import ResourceNotFound
from app.core.redis import get_redis
from app.models.transfer import StockTransfer
from app.models.user import User
from app.schemas.common import OptionalCommentRequest, PaginatedResponse, ReasonRequest
from app.schemas.transfer import StockTransferCreate, StockTransferRead
from app.services.transfer_service import TransferService

router = APIRouter(prefix="/transfers", tags=["Warehouse Stock Transfers"])


async def _done(db: AsyncSession, transfer: StockTransfer) -> StockTransfer:
    await db.commit()
    await db.refresh(transfer)
    return transfer


@router.post(
    "",
    response_model=StockTransferRead,
    status_code=status.HTTP_201_CREATED,
    summary="Request transfer",
)
async def create_transfer(
    payload: StockTransferCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.transfer"),
) -> StockTransfer:
    return await _done(db, await TransferService.create_transfer(db, current_user, payload))


@router.post("/{id}/approve", response_model=StockTransferRead, summary="Approve transfer (SoD)")
async def approve_transfer(
    id: uuid.UUID,
    payload: OptionalCommentRequest = Body(default_factory=OptionalCommentRequest),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.transfer.approve"),
) -> StockTransfer:
    return await _done(
        db, await TransferService.approve(db, current_user, id, comments=payload.comments)
    )


@router.post("/{id}/start", response_model=StockTransferRead, summary="Mark transfer in transit")
async def start_transfer(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.transfer"),
) -> StockTransfer:
    return await _done(db, await TransferService.start(db, current_user, id))


@router.post(
    "/{id}/complete",
    response_model=StockTransferRead,
    summary="Complete transfer (moves stock atomically)",
)
async def complete_transfer(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("inventory.transfer"),
) -> StockTransfer:
    return await _done(db, await TransferService.complete_transfer(db, redis, current_user, id))


@router.post("/{id}/cancel", response_model=StockTransferRead, summary="Cancel transfer")
async def cancel_transfer(
    id: uuid.UUID,
    payload: ReasonRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.transfer"),
) -> StockTransfer:
    return await _done(
        db, await TransferService.cancel(db, current_user, id, reason=payload.reason)
    )


@router.get("", response_model=PaginatedResponse[StockTransferRead], summary="List transfers")
async def list_transfers(
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[StockTransferRead]:
    base = select(StockTransfer).where(
        StockTransfer.organization_id == current_user.organization_id
    )
    if status_filter:
        base = base.where(StockTransfer.status == status_filter.upper())
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await db.execute(
            base.order_by(StockTransfer.created_at.desc()).offset((page - 1) * limit).limit(limit)
        )
    ).scalars()
    return PaginatedResponse.build(
        [StockTransferRead.model_validate(r) for r in rows], total, page, limit
    )


@router.get("/{id}", response_model=StockTransferRead, summary="Get transfer")
async def get_transfer(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> StockTransfer:
    t = (
        await db.execute(
            select(StockTransfer).where(
                StockTransfer.id == id,
                StockTransfer.organization_id == current_user.organization_id,
            )
        )
    ).scalar_one_or_none()
    if t is None:
        raise ResourceNotFound("Transfer not found.")
    return t
