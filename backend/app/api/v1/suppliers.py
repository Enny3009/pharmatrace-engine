"""Supplier master data and vendor qualification (only APPROVED + ACTIVE suppliers can receive POs)."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.common import PageParams, apply_update, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest
from app.core.state_machine import transition
from app.models.purchase_order import PurchaseOrder
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.common import (
    BulkDeleteRequest,
    BulkDeleteResult,
    OptionalCommentRequest,
    PaginatedResponse,
)
from app.schemas.purchase_order import PORead
from app.schemas.supplier import SupplierCreate, SupplierRead, SupplierStatusChange, SupplierUpdate
from app.services import deletion_service
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/suppliers", tags=["Suppliers & Vendor Qualification"])

_SORTABLE = {
    "name": Supplier.name,
    "supplier_code": Supplier.supplier_code,
    "created_at": Supplier.created_at,
}


async def _done(db: AsyncSession, supplier: Supplier) -> Supplier:
    await db.commit()
    await db.refresh(supplier)
    return supplier


@router.post(
    "",
    response_model=SupplierRead,
    status_code=status.HTTP_201_CREATED,
    summary="Onboard supplier (PENDING qualification)",
)
async def create_supplier(
    payload: SupplierCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.manage"),
) -> Supplier:
    code = payload.supplier_code.strip().upper()
    clash = (
        await db.execute(
            select(Supplier.id).where(
                Supplier.organization_id == current_user.organization_id,
                Supplier.supplier_code == code,
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(
            f"Supplier code '{code}' already exists.", code="SUPPLIER_CODE_TAKEN"
        )

    data = payload.model_dump(exclude={"supplier_code", "name"})
    supplier = Supplier(
        organization_id=current_user.organization_id,
        supplier_code=code,
        name=payload.name.strip(),
        compliance_status="PENDING",
        status="ACTIVE",
        **data,
    )
    db.add(supplier)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="SUPPLIER_CREATED",
        entity_type="SUPPLIER",
        entity_id=supplier.id,
        old_values=None,
        new_values={"supplier_code": code, "name": supplier.name, **data},
        event_type="supplier.created",
    )
    return await _done(db, supplier)


@router.get("", response_model=PaginatedResponse[SupplierRead], summary="List suppliers")
async def list_suppliers(
    search: str | None = Query(None, description="Matches name or supplier code"),
    status_filter: str | None = Query(None, alias="status"),
    compliance_status: str | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.read"),
) -> PaginatedResponse[SupplierRead]:
    stmt = select(Supplier).where(Supplier.organization_id == current_user.organization_id)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(Supplier.name.ilike(like), Supplier.supplier_code.ilike(like)))
    if status_filter:
        stmt = stmt.where(Supplier.status == status_filter.upper())
    if compliance_status:
        stmt = stmt.where(Supplier.compliance_status == compliance_status.upper())
    return await paginate(
        db, stmt, params, SupplierRead, sortable=_SORTABLE, default_sort=Supplier.name
    )


@router.get("/{supplier_id}", response_model=SupplierRead, summary="Get supplier")
async def get_supplier(
    supplier_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.read"),
) -> Supplier:
    return await get_owned(
        db, Supplier, supplier_id, current_user.organization_id, label="Supplier"
    )


@router.patch("/{supplier_id}", response_model=SupplierRead, summary="Update supplier details")
async def update_supplier(
    supplier_id: uuid.UUID,
    payload: SupplierUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.manage"),
) -> Supplier:
    supplier = await get_owned(
        db, Supplier, supplier_id, current_user.organization_id, label="Supplier", lock=True
    )
    await apply_update(
        db,
        supplier,
        payload.model_dump(exclude_unset=True),
        actor=current_user,
        action="SUPPLIER_UPDATED",
        entity_type="SUPPLIER",
        event_type="supplier.updated",
    )
    return await _done(db, supplier)


async def _change_status(
    db: AsyncSession, user: User, supplier_id: uuid.UUID, target: str, reason: str, action: str
) -> Supplier:
    supplier = await get_owned(
        db, Supplier, supplier_id, user.organization_id, label="Supplier", lock=True
    )
    if supplier.status == target:
        raise DomainError(f"Supplier is already {target}.", code="NO_CHANGE", status_code=409)
    previous = supplier.status
    supplier.status = target
    await LedgerService.record(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        action=action,
        entity_type="SUPPLIER",
        entity_id=supplier.id,
        old_values={"status": previous},
        new_values={"status": target, "reason": reason},
        event_type="supplier.status_changed",
    )
    return await _done(db, supplier)


@router.delete(
    "/{supplier_id}", response_model=SupplierRead, summary="Deactivate supplier (soft delete)"
)
async def deactivate_supplier(
    supplier_id: uuid.UUID,
    reason: str = Query("Deactivated", min_length=3, max_length=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.manage"),
) -> Supplier:
    return await _change_status(
        db, current_user, supplier_id, "INACTIVE", reason, "SUPPLIER_DEACTIVATED"
    )


@router.post(
    "/{supplier_id}/suspend",
    response_model=SupplierRead,
    summary="Suspend supplier (blocks new POs)",
)
async def suspend_supplier(
    supplier_id: uuid.UUID,
    payload: SupplierStatusChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.approve"),
) -> Supplier:
    return await _change_status(
        db, current_user, supplier_id, "SUSPENDED", payload.reason, "SUPPLIER_SUSPENDED"
    )


@router.post(
    "/{supplier_id}/reactivate", response_model=SupplierRead, summary="Reactivate supplier"
)
async def reactivate_supplier(
    supplier_id: uuid.UUID,
    payload: SupplierStatusChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.approve"),
) -> Supplier:
    return await _change_status(
        db, current_user, supplier_id, "ACTIVE", payload.reason, "SUPPLIER_REACTIVATED"
    )


async def _qualify(
    db: AsyncSession, user: User, supplier_id: uuid.UUID, target: str, comments: str | None
) -> Supplier:
    supplier = await get_owned(
        db, Supplier, supplier_id, user.organization_id, label="Supplier", lock=True
    )
    previous = transition("SUPPLIER_COMPLIANCE", supplier, target, field="compliance_status")
    await LedgerService.record(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        action=f"SUPPLIER_QUALIFICATION_{target}",
        entity_type="SUPPLIER",
        entity_id=supplier.id,
        old_values={"compliance_status": previous},
        new_values={"compliance_status": target, "comments": comments},
        event_type="supplier.qualification_changed",
    )
    return await _done(db, supplier)


@router.post(
    "/{supplier_id}/approve", response_model=SupplierRead, summary="Approve supplier qualification"
)
async def approve_supplier(
    supplier_id: uuid.UUID,
    payload: OptionalCommentRequest = OptionalCommentRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.approve"),
) -> Supplier:
    return await _qualify(db, current_user, supplier_id, "APPROVED", payload.comments)


@router.post(
    "/{supplier_id}/review",
    response_model=SupplierRead,
    summary="Put supplier under compliance review",
)
async def review_supplier(
    supplier_id: uuid.UUID,
    payload: OptionalCommentRequest = OptionalCommentRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.approve"),
) -> Supplier:
    return await _qualify(db, current_user, supplier_id, "UNDER_REVIEW", payload.comments)


@router.post(
    "/{supplier_id}/reject", response_model=SupplierRead, summary="Reject supplier qualification"
)
async def reject_supplier(
    supplier_id: uuid.UUID,
    payload: OptionalCommentRequest = OptionalCommentRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.approve"),
) -> Supplier:
    return await _qualify(db, current_user, supplier_id, "REJECTED", payload.comments)


@router.get(
    "/{supplier_id}/purchase-orders",
    response_model=PaginatedResponse[PORead],
    summary="Supplier's purchase orders",
)
async def supplier_purchase_orders(
    supplier_id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("purchase_order.read"),
) -> PaginatedResponse[PORead]:
    await get_owned(db, Supplier, supplier_id, current_user.organization_id, label="Supplier")
    stmt = (
        select(PurchaseOrder)
        .where(
            PurchaseOrder.organization_id == current_user.organization_id,
            PurchaseOrder.supplier_id == supplier_id,
        )
        .options(selectinload(PurchaseOrder.items))
    )
    return await paginate(
        db,
        stmt,
        params,
        PORead,
        sortable={"created_at": PurchaseOrder.created_at},
        default_sort=PurchaseOrder.created_at,
    )


@router.post(
    "/delete",
    response_model=BulkDeleteResult,
    summary="Delete unused suppliers permanently",
    description="Deletes each supplier that nothing refers to yet. Anything with history is "
    "skipped with the reason (deactivate it instead). Recorded in the audit ledger.",
)
async def delete_suppliers(
    payload: BulkDeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("supplier.manage"),
) -> BulkDeleteResult:
    return await deletion_service.bulk_delete(
        db, current_user, payload.ids, deletion_service.SUPPLIER
    )
