import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import ResourceNotFound
from app.core.redis import get_redis
from app.models.transfer import InventoryAdjustment
from app.models.user import User
from app.schemas.common import DecisionRequest, OptionalCommentRequest, PaginatedResponse
from app.schemas.transfer import InventoryAdjustmentCreate, InventoryAdjustmentRead
from app.services.adjustment_service import AdjustmentService

router = APIRouter(prefix="/inventory/adjustments", tags=["Inventory Adjustments"])


@router.post(
    "",
    response_model=InventoryAdjustmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Request adjustment (small variances apply immediately; large ones need approval)",
)
async def request_adjustment(
    payload: InventoryAdjustmentCreate,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("inventory.adjust"),
) -> InventoryAdjustment:
    adj = await AdjustmentService.request_adjustment(db, redis, current_user, payload)
    await db.commit()
    await db.refresh(adj)
    return adj


@router.post(
    "/{id}/approve",
    response_model=InventoryAdjustmentRead,
    summary="Approve and execute adjustment (SoD)",
)
async def approve_adjustment(
    id: uuid.UUID,
    payload: OptionalCommentRequest = Body(default_factory=OptionalCommentRequest),
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("inventory.adjust.approve"),
) -> InventoryAdjustment:
    adj = await AdjustmentService.approve(db, redis, current_user, id, comments=payload.comments)
    await db.commit()
    await db.refresh(adj)
    return adj


@router.post("/{id}/reject", response_model=InventoryAdjustmentRead, summary="Reject adjustment")
async def reject_adjustment(
    id: uuid.UUID,
    payload: DecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.adjust.approve"),
) -> InventoryAdjustment:
    adj = await AdjustmentService.reject(db, current_user, id, comments=payload.comments)
    await db.commit()
    await db.refresh(adj)
    return adj


@router.get(
    "", response_model=PaginatedResponse[InventoryAdjustmentRead], summary="List adjustments"
)
async def list_adjustments(
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[InventoryAdjustmentRead]:
    base = select(InventoryAdjustment).where(
        InventoryAdjustment.organization_id == current_user.organization_id
    )
    if status_filter:
        base = base.where(InventoryAdjustment.status == status_filter.upper())
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await db.execute(
            base.options(selectinload(InventoryAdjustment.inventory))
            .order_by(InventoryAdjustment.created_at.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
    ).scalars()
    items = []
    for r in rows:
        item = InventoryAdjustmentRead.model_validate(r)
        item.product_id = r.inventory.product_id
        item.batch_id = r.inventory.batch_id
        item.storage_location_id = r.inventory.storage_location_id
        items.append(item)
    return PaginatedResponse.build(items, total, page, limit)


@router.get("/{id}", response_model=InventoryAdjustmentRead, summary="Get adjustment")
async def get_adjustment(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> InventoryAdjustment:
    adj = (
        await db.execute(
            select(InventoryAdjustment).where(
                InventoryAdjustment.id == id,
                InventoryAdjustment.organization_id == current_user.organization_id,
            )
        )
    ).scalar_one_or_none()
    if adj is None:
        raise ResourceNotFound("Adjustment not found.")
    return adj
