import uuid

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import ResourceNotFound
from app.models.purchase_order import PurchaseOrder
from app.models.receipt import GoodsReceipt
from app.models.user import User
from app.schemas.common import (
    DecisionRequest,
    OptionalCommentRequest,
    PaginatedResponse,
    ReasonRequest,
)
from app.schemas.purchase_order import (
    POCreate,
    POItemCreate,
    POItemRead,
    POItemUpdate,
    PORead,
    POUpdate,
)
from app.schemas.receipt import GoodsReceiptRead, POReceiptCreate
from app.services.purchase_order_service import PurchaseOrderService
from app.services.receiving_service import ReceivingService

router = APIRouter(prefix="/purchase-orders", tags=["Purchase Orders & Procurement"])


async def _reload(db: AsyncSession, po_id: uuid.UUID) -> PurchaseOrder:
    return (
        await db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == po_id)
            .options(selectinload(PurchaseOrder.items))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@router.post(
    "",
    response_model=PORead,
    status_code=status.HTTP_201_CREATED,
    summary="Create purchase order draft",
)
async def create_purchase_order(
    payload: POCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
) -> PurchaseOrder:
    po = await PurchaseOrderService.create(db, current_user, payload)
    await db.commit()
    return await _reload(db, po.id)


@router.post(
    "/{id}/submit",
    response_model=PORead,
    summary="Submit draft for approval (opens approval request)",
)
async def submit_purchase_order(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
) -> PurchaseOrder:
    await PurchaseOrderService.submit(db, current_user, id)
    await db.commit()
    return await _reload(db, id)


@router.post(
    "/{id}/approve", response_model=PORead, summary="Approve purchase order (Separation of Duties)"
)
async def approve_purchase_order(
    id: uuid.UUID,
    payload: OptionalCommentRequest = Body(default_factory=OptionalCommentRequest),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.approve"),
) -> PurchaseOrder:
    await PurchaseOrderService.approve(db, current_user, id, comments=payload.comments)
    await db.commit()
    return await _reload(db, id)


@router.post("/{id}/reject", response_model=PORead, summary="Reject purchase order")
async def reject_purchase_order(
    id: uuid.UUID,
    payload: DecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.approve"),
) -> PurchaseOrder:
    await PurchaseOrderService.reject(db, current_user, id, comments=payload.comments)
    await db.commit()
    return await _reload(db, id)


@router.post("/{id}/cancel", response_model=PORead, summary="Cancel purchase order")
async def cancel_purchase_order(
    id: uuid.UUID,
    payload: ReasonRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
) -> PurchaseOrder:
    await PurchaseOrderService.cancel(db, current_user, id, reason=payload.reason)
    await db.commit()
    return await _reload(db, id)


@router.get("", response_model=PaginatedResponse[PORead], summary="List purchase orders")
async def list_purchase_orders(
    status_filter: str | None = Query(None, alias="status"),
    supplier_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.read"),
) -> PaginatedResponse[PORead]:
    base = select(PurchaseOrder).where(
        PurchaseOrder.organization_id == current_user.organization_id
    )
    if status_filter:
        base = base.where(PurchaseOrder.status == status_filter.upper())
    if supplier_id:
        base = base.where(PurchaseOrder.supplier_id == supplier_id)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await db.execute(
            base.options(selectinload(PurchaseOrder.items))
            .order_by(PurchaseOrder.created_at.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
    ).scalars()
    return PaginatedResponse.build([PORead.model_validate(r) for r in rows], total, page, limit)


@router.get("/{id}", response_model=PORead, summary="Get purchase order")
async def get_purchase_order(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.read"),
) -> PurchaseOrder:
    po = (
        await db.execute(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.id == id,
                PurchaseOrder.organization_id == current_user.organization_id,
            )
            .options(selectinload(PurchaseOrder.items))
        )
    ).scalar_one_or_none()
    if po is None:
        raise ResourceNotFound("Purchase order not found.")
    return po


@router.patch("/{id}", response_model=PORead, summary="Edit draft purchase order header")
async def update_purchase_order(
    id: uuid.UUID,
    payload: POUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
) -> PurchaseOrder:
    await PurchaseOrderService.update_header(
        db, current_user, id, payload.model_dump(exclude_unset=True)
    )
    await db.commit()
    return await _reload(db, id)


@router.delete(
    "/{id}",
    response_model=PORead,
    summary="Cancel a purchase order (records are never hard-deleted)",
)
async def delete_purchase_order(
    id: uuid.UUID,
    reason: str = Query("Cancelled by requester", min_length=3, max_length=1000),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
) -> PurchaseOrder:
    await PurchaseOrderService.cancel(db, current_user, id, reason=reason)
    await db.commit()
    return await _reload(db, id)


@router.get("/{id}/items", response_model=list[POItemRead], summary="Purchase order lines")
async def list_po_items(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.read"),
):  # noqa: ANN201
    po = await get_purchase_order(id, db, current_user)
    return list(po.items)


@router.post(
    "/{id}/items",
    response_model=POItemRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add line to draft",
)
async def add_po_item(
    id: uuid.UUID,
    payload: POItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
):  # noqa: ANN201
    line = await PurchaseOrderService.add_item(db, current_user, id, payload)
    await db.commit()
    await db.refresh(line)
    return line


@router.patch("/{id}/items/{item_id}", response_model=POItemRead, summary="Update draft line")
async def update_po_item(
    id: uuid.UUID,
    item_id: uuid.UUID,
    payload: POItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
):  # noqa: ANN201
    line = await PurchaseOrderService.update_item(
        db, current_user, id, item_id, payload.model_dump(exclude_unset=True)
    )
    await db.commit()
    await db.refresh(line)
    return line


@router.delete(
    "/{id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove draft line"
)
async def remove_po_item(
    id: uuid.UUID,
    item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.create"),
) -> None:
    await PurchaseOrderService.remove_item(db, current_user, id, item_id)
    await db.commit()


@router.get(
    "/{id}/receipts", response_model=list[GoodsReceiptRead], summary="Goods receipts for this PO"
)
async def list_po_receipts(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.read"),
) -> list[GoodsReceipt]:
    await get_purchase_order(id, db, current_user)
    return list(
        (
            await db.execute(
                select(GoodsReceipt)
                .where(
                    GoodsReceipt.purchase_order_id == id,
                    GoodsReceipt.organization_id == current_user.organization_id,
                )
                .options(selectinload(GoodsReceipt.items), selectinload(GoodsReceipt.inspections))
                .order_by(GoodsReceipt.received_at.desc())
            )
        ).scalars()
    )


@router.post(
    "/{id}/receipts",
    response_model=GoodsReceiptRead,
    status_code=status.HTTP_201_CREATED,
    summary="Receive goods against this PO",
)
async def create_po_receipt(
    id: uuid.UUID,
    payload: POReceiptCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.create"),
) -> GoodsReceipt:
    receipt = await ReceivingService.create_receipt(
        db,
        current_user,
        purchase_order_id=id,
        warehouse_id=payload.warehouse_id,
        receipt_number=payload.receipt_number,
        notes=payload.notes,
        items=payload.items,
    )
    await db.commit()
    return await ReceivingService.get_receipt(db, current_user.organization_id, receipt.id)
