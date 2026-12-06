# app/api/v1/inventory.py
"""Inventory matrix, FEFO, and stock movements (issue / return / write-off)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.redis import get_redis
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.product import Product
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.common import PaginatedResponse
from app.schemas.inventory import (
    FEFOResponse,
    InventoryRead,
    InventorySummary,
    StockIssueRequest,
    StockMovementRead,
    StockReturnRequest,
    StockWriteOffRequest,
)
from app.services.inventory_service import InventoryService
from app.services.signature_service import SignatureService
from app.services.stock_service import StockReturnService, WriteOffService

router = APIRouter(tags=["Physical Inventory & Stock Allocations"])

_INV_SORT = {
    "quantity_available": Inventory.quantity_available,
    "quantity_on_hand": Inventory.quantity_on_hand,
    "updated_at": Inventory.updated_at,
    "expiry_date": Batch.expiry_date,
}


def _usable_stock(org: uuid.UUID, today: date):  # noqa: ANN202
    """Usable units per product: QC-released, in-date stock that is not reserved."""
    usable = func.coalesce(
        func.sum(Inventory.quantity_available).filter(
            Batch.quality_status == "APPROVED", Batch.expiry_date > today
        ),
        0,
    )
    return (
        select(Product.id.label("product_id"), Product.name.label("name"))
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .outerjoin(Batch, Batch.id == Inventory.batch_id)
        .where(
            Product.organization_id == org,
            Product.status == "ACTIVE",
            Product.reorder_level > 0,
        )
        .group_by(Product.id, Product.name, Product.reorder_level)
        .having(usable <= Product.reorder_level)
    )


@router.get("/inventory", response_model=PaginatedResponse[InventoryRead], summary="List inventory")
async def list_inventory(
    product_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    batch_status: str | None = Query(
        None, description="Batch quality status, e.g. APPROVED, QUARANTINED"
    ),
    expiry_before: date | None = None,
    low_stock: bool = Query(
        False, description="Only products whose usable stock is at or below the reorder level"
    ),
    include_empty: bool = False,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[InventoryRead]:
    org = current_user.organization_id
    stmt = (
        select(Inventory)
        .join(Batch, Batch.id == Inventory.batch_id)
        .join(StorageLocation, StorageLocation.id == Inventory.storage_location_id)
        .where(Inventory.organization_id == org)
    )
    if not include_empty:
        stmt = stmt.where(Inventory.quantity_on_hand > 0)
    if product_id:
        stmt = stmt.where(Inventory.product_id == product_id)
    if batch_id:
        stmt = stmt.where(Inventory.batch_id == batch_id)
    if warehouse_id:
        stmt = stmt.where(StorageLocation.warehouse_id == warehouse_id)
    if location_id:
        stmt = stmt.where(Inventory.storage_location_id == location_id)
    if batch_status:
        stmt = stmt.where(Batch.quality_status == batch_status.upper())
    if expiry_before:
        stmt = stmt.where(Batch.expiry_date <= expiry_before)
    if low_stock:
        low = _usable_stock(org, date.today()).subquery()
        stmt = stmt.where(Inventory.product_id.in_(select(low.c.product_id)))
    return await paginate(
        db, stmt, params, InventoryRead, sortable=_INV_SORT, default_sort=Inventory.updated_at
    )


@router.get(
    "/inventory/summary", response_model=InventorySummary, summary="Inventory dashboard summary"
)
async def inventory_summary(
    db: AsyncSession = Depends(get_db), current_user: User = require("inventory.read")
) -> InventorySummary:
    org = current_user.organization_id
    today = date.today()
    # Quarantine counts stock of quarantined batches only, so it matches the Quarantined filter;
    # rejected, recalled and expired stock is held too, but is not "in quarantine".
    totals = (
        await db.execute(
            select(
                func.coalesce(func.sum(Inventory.quantity_on_hand), 0),
                func.coalesce(
                    func.sum(Inventory.quantity_on_hand).filter(
                        Batch.quality_status == "QUARANTINED"
                    ),
                    0,
                ),
            )
            .join(Batch, Batch.id == Inventory.batch_id)
            .where(Inventory.organization_id == org)
        )
    ).one()
    # Usable stock: released for use (QC approved), not expired and not reserved.
    usable = (
        await db.execute(
            select(func.coalesce(func.sum(Inventory.quantity_available), 0))
            .join(Batch, Batch.id == Inventory.batch_id)
            .where(
                Inventory.organization_id == org,
                Batch.quality_status == "APPROVED",
                Batch.expiry_date > today,
            )
        )
    ).scalar_one()
    products = (
        await db.execute(
            select(func.count())
            .select_from(Product)
            .where(Product.organization_id == org, Product.status == "ACTIVE")
        )
    ).scalar_one()
    low_rows = (await db.execute(_usable_stock(org, today))).all()
    stocked = set(
        (
            await db.execute(
                select(Inventory.product_id).where(
                    Inventory.organization_id == org,
                    Inventory.quantity_on_hand > 0,
                    Inventory.product_id.in_([r.product_id for r in low_rows]),
                )
            )
        )
        .scalars()
        .all()
    )

    def _batches(*cond) -> object:  # noqa: ANN002
        return select(func.count()).select_from(Batch).where(Batch.organization_id == org, *cond)

    expired = (
        await db.execute(_batches(Batch.expiry_date <= today, Batch.quantity_available > 0))
    ).scalar_one()
    expiring = (
        await db.execute(
            _batches(
                Batch.expiry_date > today,
                Batch.expiry_date <= today + timedelta(days=30),
                Batch.quantity_available > 0,
            )
        )
    ).scalar_one()
    quarantined = (await db.execute(_batches(Batch.quality_status == "QUARANTINED"))).scalar_one()
    per_wh = (
        await db.execute(
            select(Warehouse.code, func.coalesce(func.sum(Inventory.quantity_on_hand), 0))
            .join(StorageLocation, StorageLocation.warehouse_id == Warehouse.id)
            .outerjoin(Inventory, Inventory.storage_location_id == StorageLocation.id)
            .where(Warehouse.organization_id == org)
            .group_by(Warehouse.code)
            .order_by(Warehouse.code)
        )
    ).all()
    return InventorySummary(
        total_products=products,
        total_units_on_hand=Decimal(totals[0]),
        total_units_available=Decimal(usable),
        total_units_quarantined=Decimal(totals[1]),
        low_stock_products=len(low_rows),
        low_stock_without_stock=sorted(r.name for r in low_rows if r.product_id not in stocked),
        expired_batches=expired,
        expiring_batches_30_days=expiring,
        quarantined_batches=quarantined,
        warehouse_totals=[
            {"warehouse": code, "quantity_on_hand": str(qty)} for code, qty in per_wh
        ],
    )


@router.get(
    "/inventory/fefo-recommendation",
    response_model=FEFOResponse,
    summary="FEFO allocation recommendation",
)
async def fefo_recommendation(
    product_id: uuid.UUID,
    quantity: Decimal = Query(..., gt=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> FEFOResponse:
    await get_owned(db, Product, product_id, current_user.organization_id, label="Product")
    return await InventoryService.get_fefo_recommendation(
        db, current_user.organization_id, product_id, quantity
    )


@router.get(
    "/products/{id}/fefo", response_model=FEFOResponse, summary="FEFO allocation for a product"
)
async def get_fefo_recommendation(
    id: uuid.UUID,
    quantity: Decimal = Query(..., gt=0, description="Desired allocation quantity"),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> FEFOResponse:
    await get_owned(db, Product, id, current_user.organization_id, label="Product")
    return await InventoryService.get_fefo_recommendation(
        db, current_user.organization_id, id, quantity
    )


@router.get(
    "/inventory/{inventory_id:uuid}", response_model=InventoryRead, summary="Get inventory record"
)
async def get_inventory(
    inventory_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> Inventory:
    return await get_owned(
        db, Inventory, inventory_id, current_user.organization_id, label="Inventory record"
    )


@router.get(
    "/inventory/{inventory_id:uuid}/movements",
    response_model=PaginatedResponse[StockMovementRead],
    summary="Movement history of an inventory record",
)
async def inventory_movements(
    inventory_id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[StockMovementRead]:
    await get_owned(
        db, Inventory, inventory_id, current_user.organization_id, label="Inventory record"
    )
    stmt = select(StockMovement).where(StockMovement.inventory_id == inventory_id)
    return await paginate(
        db,
        stmt,
        params,
        StockMovementRead,
        sortable={"created_at": StockMovement.created_at},
        default_sort=StockMovement.created_at,
    )


# ------------------------------------------------------------------ stock movements
@router.post(
    "/stock-movements/issue",
    response_model=StockMovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Issue stock (Redis lock + row lock + optimistic version)",
)
async def issue_stock(
    payload: StockIssueRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("inventory.issue"),
) -> StockMovement:
    return await InventoryService.issue_stock_guarded(
        db=db,
        redis=redis,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        payload=payload,
    )


@router.post(
    "/stock-movements/return",
    response_model=StockMovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Return previously issued stock",
)
async def return_stock(
    payload: StockReturnRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("inventory.issue"),
) -> StockMovement:
    movement = await StockReturnService.return_stock(db, redis, current_user, payload)
    await db.commit()
    await db.refresh(movement)
    return movement


@router.post(
    "/stock-movements/write-off",
    response_model=StockMovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Write off stock (21 CFR Part 11 e-signature required)",
)
async def write_off_stock(
    payload: StockWriteOffRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("inventory.write_off"),
) -> StockMovement:
    inventory = await get_owned(
        db, Inventory, payload.inventory_id, current_user.organization_id, label="Inventory record"
    )
    signature = await SignatureService.sign(
        db,
        request,
        current_user,
        entity_type="INVENTORY",
        entity_id=inventory.id,
        meaning="WRITE_OFF",
        allowed_meanings={"WRITE_OFF"},
        reauth_password=payload.reauth_password,
        snapshot={
            "inventory_id": inventory.id,
            "batch_id": inventory.batch_id,
            "quantity": payload.quantity,
            "category": payload.category.value,
            "reason": payload.reason,
            "quantity_on_hand_before": inventory.quantity_on_hand,
        },
    )
    movement = await WriteOffService.write_off(db, redis, current_user, payload, signature.id)
    await db.commit()
    await db.refresh(movement)
    return movement


@router.get(
    "/stock-movements",
    response_model=PaginatedResponse[StockMovementRead],
    summary="List stock movements",
)
async def list_stock_movements(
    movement_type: str | None = None,
    product_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    performed_by: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[StockMovementRead]:
    stmt = select(StockMovement).where(
        StockMovement.organization_id == current_user.organization_id
    )
    conds = []
    if movement_type:
        conds.append(StockMovement.movement_type == movement_type.upper())
    if product_id:
        conds.append(StockMovement.product_id == product_id)
    if batch_id:
        conds.append(StockMovement.batch_id == batch_id)
    if location_id:
        conds.append(StockMovement.storage_location_id == location_id)
    if performed_by:
        conds.append(StockMovement.performed_by == performed_by)
    if date_from:
        conds.append(func.date(StockMovement.created_at) >= date_from)
    if date_to:
        conds.append(func.date(StockMovement.created_at) <= date_to)
    if conds:
        stmt = stmt.where(and_(*conds))
    return await paginate(
        db,
        stmt,
        params,
        StockMovementRead,
        sortable={"created_at": StockMovement.created_at},
        default_sort=StockMovement.created_at,
    )


@router.get(
    "/stock-movements/{movement_id:uuid}",
    response_model=StockMovementRead,
    summary="Get stock movement",
)
async def get_stock_movement(
    movement_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> StockMovement:
    return await get_owned(
        db, StockMovement, movement_id, current_user.organization_id, label="Stock movement"
    )
