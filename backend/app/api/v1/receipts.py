"""Goods receipts (guideline 1 path: /goods-receipts; guideline 2 alias: /receipts)."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.common import PageParams, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.models.receipt import GoodsReceipt, GoodsReceiptItem
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.receipt import (
    AcceptReceiptRequest,
    GoodsReceiptCreate,
    GoodsReceiptItemRead,
    GoodsReceiptRead,
    GoodsReceiptUpdate,
    InspectionCreate,
    InspectionRead,
    RejectReceiptRequest,
)
from app.services.receiving_service import ReceivingService

router = APIRouter(prefix="/goods-receipts", tags=["Goods Receipts & Receiving Inspection"])


async def _load(db: AsyncSession, receipt_id: uuid.UUID) -> GoodsReceipt:
    return (
        await db.execute(
            select(GoodsReceipt)
            .where(GoodsReceipt.id == receipt_id)
            .options(selectinload(GoodsReceipt.items), selectinload(GoodsReceipt.inspections))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@router.post(
    "",
    response_model=GoodsReceiptRead,
    status_code=status.HTTP_201_CREATED,
    summary="Log goods receipt against an approved PO",
)
async def create_goods_receipt(
    payload: GoodsReceiptCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.create"),
) -> GoodsReceipt:
    receipt = await ReceivingService.create_receipt(
        db,
        current_user,
        purchase_order_id=payload.purchase_order_id,
        warehouse_id=payload.warehouse_id,
        receipt_number=payload.receipt_number,
        notes=payload.notes,
        items=payload.items,
    )
    await db.commit()
    return await _load(db, receipt.id)


@router.get("", response_model=PaginatedResponse[GoodsReceiptRead], summary="List goods receipts")
async def list_goods_receipts(
    status_filter: str | None = None,
    purchase_order_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.read"),
) -> PaginatedResponse[GoodsReceiptRead]:
    stmt = (
        select(GoodsReceipt)
        .where(GoodsReceipt.organization_id == current_user.organization_id)
        .options(selectinload(GoodsReceipt.items), selectinload(GoodsReceipt.inspections))
    )
    if status_filter:
        stmt = stmt.where(GoodsReceipt.status == status_filter.upper())
    if purchase_order_id:
        stmt = stmt.where(GoodsReceipt.purchase_order_id == purchase_order_id)
    if warehouse_id:
        stmt = stmt.where(GoodsReceipt.warehouse_id == warehouse_id)
    return await paginate(
        db,
        stmt,
        params,
        GoodsReceiptRead,
        sortable={
            "received_at": GoodsReceipt.received_at,
            "receipt_number": GoodsReceipt.receipt_number,
        },
        default_sort=GoodsReceipt.received_at,
    )


@router.get("/{receipt_id}", response_model=GoodsReceiptRead, summary="Get goods receipt")
async def get_goods_receipt(
    receipt_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.read"),
) -> GoodsReceipt:
    return await ReceivingService.get_receipt(db, current_user.organization_id, receipt_id)


@router.patch(
    "/{receipt_id}", response_model=GoodsReceiptRead, summary="Correct a receipt before inspection"
)
async def update_goods_receipt(
    receipt_id: uuid.UUID,
    payload: GoodsReceiptUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.create"),
) -> GoodsReceipt:
    await ReceivingService.update_receipt(
        db,
        current_user,
        receipt_id,
        notes=payload.notes,
        item_quantities=payload.item_quantities,
        notes_set="notes" in payload.model_fields_set,
    )
    await db.commit()
    return await _load(db, receipt_id)


@router.get(
    "/{receipt_id}/items", response_model=list[GoodsReceiptItemRead], summary="Receipt lines"
)
async def receipt_items(
    receipt_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.read"),
) -> list[GoodsReceiptItem]:
    receipt = await ReceivingService.get_receipt(db, current_user.organization_id, receipt_id)
    return list(receipt.items)


@router.post(
    "/{receipt_id}/inspect",
    response_model=InspectionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record inspection (PASSED + batch details also accepts the receipt)",
)
async def inspect_goods_receipt(
    receipt_id: uuid.UUID,
    payload: InspectionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
):  # noqa: ANN201
    inspection = await ReceivingService.record_result(
        db, current_user, receipt_id, result=payload.result.value, notes=payload.notes
    )
    details = payload.batch_details()
    if payload.result.value == "PASSED" and details is not None:
        await ReceivingService.accept(db, current_user, receipt_id, details)
    await db.commit()
    await db.refresh(inspection)
    return inspection


@router.post(
    "/{receipt_id}/accept",
    response_model=GoodsReceiptRead,
    summary="Accept inspected goods (full or partial)",
)
async def accept_goods_receipt(
    receipt_id: uuid.UUID,
    payload: AcceptReceiptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> GoodsReceipt:
    await ReceivingService.accept(
        db, current_user, receipt_id, payload, payload.accepted_quantities
    )
    await db.commit()
    return await _load(db, receipt_id)


@router.post(
    "/{receipt_id}/reject", response_model=GoodsReceiptRead, summary="Reject the whole shipment"
)
async def reject_goods_receipt(
    receipt_id: uuid.UUID,
    payload: RejectReceiptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> GoodsReceipt:
    await ReceivingService.reject(db, current_user, receipt_id, reason=payload.reason)
    await db.commit()
    return await _load(db, receipt_id)


# Guideline-2 path alias, hidden from the OpenAPI document to avoid duplicate operations.
alias_router = APIRouter(prefix="/receipts", include_in_schema=False)
for _route in router.routes:
    alias_router.add_api_route(
        _route.path.removeprefix("/goods-receipts"),  # type: ignore[attr-defined]
        _route.endpoint,  # type: ignore[attr-defined]
        methods=list(_route.methods),  # type: ignore[attr-defined]
        response_model=_route.response_model,  # type: ignore[attr-defined]
        status_code=_route.status_code,  # type: ignore[attr-defined]
    )
