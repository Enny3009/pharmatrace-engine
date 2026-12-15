# app/api/v1/approvals.py
import uuid
from decimal import Decimal

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import ResourceNotFound
from app.core.permissions import PERMISSIONS
from app.core.redis import get_redis
from app.models.approval import ApprovalRequest
from app.models.batch import Batch
from app.models.inventory import Inventory
from app.models.platform import ApprovalComment
from app.models.purchase_order import PurchaseOrder
from app.models.supplier import Supplier
from app.models.transfer import InventoryAdjustment, StockTransfer
from app.models.user import User
from app.schemas.approval import (
    ApprovalCommentCreate,
    ApprovalCommentRead,
    ApprovalDecisionRequest,
    ApprovalRequestRead,
)
from app.schemas.common import PaginatedResponse
from app.services.approval_service import ApprovalService
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/approvals", tags=["Approval Workflows"])

# Which permission a user needs to decide each kind of request (in addition to approval.decide).
_DECIDE_PERMISSION: dict[str, str] = {
    "PURCHASE_ORDER": "purchase_order.approve",
    "INVENTORY_ADJUSTMENT": "inventory.adjust.approve",
    "STOCK_TRANSFER": "inventory.transfer.approve",
    "BATCH_RELEASE": "batch.release",
    "SUPPLIER_APPROVAL": "supplier.approve",
}
# What each kind of request is called in a sentence, for the refusal message.
_REQUEST_NOUN: dict[str, str] = {
    "PURCHASE_ORDER": "purchase orders",
    "INVENTORY_ADJUSTMENT": "stock adjustments",
    "STOCK_TRANSFER": "stock transfers",
    "BATCH_RELEASE": "batch releases",
    "SUPPLIER_APPROVAL": "suppliers",
}
assert set(_DECIDE_PERMISSION.values()) <= set(PERMISSIONS)


async def _page(
    db: AsyncSession,
    base,
    page: int,
    limit: int,  # noqa: ANN001
) -> PaginatedResponse[ApprovalRequestRead]:
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await db.execute(
            base.order_by(ApprovalRequest.requested_at.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
    ).scalars()
    items = [ApprovalRequestRead.model_validate(r) for r in rows]
    labels = await _reference_labels(db, items)
    for item in items:
        item.reference_label = labels.get(item.reference_id)
    return PaginatedResponse.build(items, total, page, limit)


def _units(value: Decimal) -> str:
    n = value.normalize()
    return f"{n:,.0f}" if n == n.to_integral_value() else f"{n:,}"


async def _reference_labels(
    db: AsyncSession, items: list[ApprovalRequestRead]
) -> dict[uuid.UUID, str]:
    """Human-readable names for what each request is about (PO number, batch, supplier)."""
    ids: dict[str, list[uuid.UUID]] = {}
    for item in items:
        ids.setdefault(item.request_type, []).append(item.reference_id)
    labels: dict[uuid.UUID, str] = {}
    if po_ids := ids.get("PURCHASE_ORDER"):
        for pid, number in await db.execute(
            select(PurchaseOrder.id, PurchaseOrder.po_number).where(PurchaseOrder.id.in_(po_ids))
        ):
            labels[pid] = number
    if transfer_ids := ids.get("STOCK_TRANSFER"):
        for tid, number, quantity in await db.execute(
            select(StockTransfer.id, Batch.batch_number, StockTransfer.quantity)
            .join(Batch, Batch.id == StockTransfer.batch_id)
            .where(StockTransfer.id.in_(transfer_ids))
        ):
            labels[tid] = f"Batch {number}, {_units(quantity)} units"
    if adjustment_ids := ids.get("INVENTORY_ADJUSTMENT"):
        for aid, number, difference in await db.execute(
            select(InventoryAdjustment.id, Batch.batch_number, InventoryAdjustment.difference)
            .join(Inventory, Inventory.id == InventoryAdjustment.inventory_id)
            .join(Batch, Batch.id == Inventory.batch_id)
            .where(InventoryAdjustment.id.in_(adjustment_ids))
        ):
            sign = "+" if difference > 0 else ""
            labels[aid] = f"Batch {number}, {sign}{_units(difference)} units"
    if batch_ids := ids.get("BATCH_RELEASE"):
        for bid, number in await db.execute(
            select(Batch.id, Batch.batch_number).where(Batch.id.in_(batch_ids))
        ):
            labels[bid] = f"Batch {number}"
    if supplier_ids := ids.get("SUPPLIER_APPROVAL"):
        for sid, name in await db.execute(
            select(Supplier.id, Supplier.name).where(Supplier.id.in_(supplier_ids))
        ):
            labels[sid] = name
    return labels


@router.get(
    "", response_model=PaginatedResponse[ApprovalRequestRead], summary="List approval requests"
)
async def list_approvals(
    status_filter: str | None = Query(None, alias="status"),
    request_type: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("approval.read"),
) -> PaginatedResponse[ApprovalRequestRead]:
    base = select(ApprovalRequest).where(
        ApprovalRequest.organization_id == current_user.organization_id
    )
    if status_filter:
        base = base.where(ApprovalRequest.status == status_filter.upper())
    if request_type:
        base = base.where(ApprovalRequest.request_type == request_type.upper())
    return await _page(db, base, page, limit)


@router.get(
    "/pending",
    response_model=PaginatedResponse[ApprovalRequestRead],
    summary="Pending requests the current user is allowed to decide (excludes their own)",
)
async def my_pending_approvals(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("approval.read"),
) -> PaginatedResponse[ApprovalRequestRead]:
    decidable = [t for t, perm in _DECIDE_PERMISSION.items() if perm in current_user.permissions]
    base = select(ApprovalRequest).where(
        ApprovalRequest.organization_id == current_user.organization_id,
        ApprovalRequest.status == "PENDING",
        ApprovalRequest.requested_by != current_user.id,
        ApprovalRequest.request_type.in_(decidable),
    )
    return await _page(db, base, page, limit)


@router.get("/{id}", response_model=ApprovalRequestRead, summary="Get approval request")
async def get_approval(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("approval.read"),
) -> ApprovalRequest:
    req = (
        await db.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.id == id,
                ApprovalRequest.organization_id == current_user.organization_id,
            )
        )
    ).scalar_one_or_none()
    if req is None:
        raise ResourceNotFound("Approval request not found.")
    return req


async def _decide(
    db: AsyncSession,
    redis: aioredis.Redis,
    user: User,
    approval_id: uuid.UUID,
    approve: bool,
    comments: str,
) -> ApprovalRequest:
    req_type = (
        await db.execute(
            select(ApprovalRequest.request_type).where(
                ApprovalRequest.id == approval_id,
                ApprovalRequest.organization_id == user.organization_id,
            )
        )
    ).scalar_one_or_none()
    if req_type is None:
        raise ResourceNotFound("Approval request not found.")
    needed = _DECIDE_PERMISSION.get(req_type)
    if needed and needed not in user.permissions:
        from app.core.exceptions import PermissionDenied

        noun = _REQUEST_NOUN.get(req_type, "this kind of request")
        raise PermissionDenied(
            f"Your role can't approve or reject {noun}. Ask someone whose role can, "
            "or ask an administrator to change your role.",
            code="INSUFFICIENT_PERMISSIONS",
            details={"missing": [needed]},
        )
    req = await ApprovalService.decide(
        db, redis, approver=user, approval_id=approval_id, approve=approve, comments=comments
    )
    await db.commit()
    await db.refresh(req)
    return req


@router.post(
    "/{id}/approve",
    response_model=ApprovalRequestRead,
    summary="Approve request and execute the underlying action (SoD enforced)",
)
async def approve_request(
    id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("approval.decide"),
) -> ApprovalRequest:
    return await _decide(db, redis, current_user, id, True, payload.comments)


@router.post("/{id}/reject", response_model=ApprovalRequestRead, summary="Reject request")
async def reject_request(
    id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
    current_user: User = require("approval.decide"),
) -> ApprovalRequest:
    return await _decide(db, redis, current_user, id, False, payload.comments)


@router.get(
    "/{id}/comments",
    response_model=list[ApprovalCommentRead],
    summary="Discussion thread on a request",
)
async def list_comments(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("approval.read"),
) -> list[ApprovalComment]:
    await get_approval(id, db, current_user)
    return list(
        (
            await db.execute(
                select(ApprovalComment)
                .where(ApprovalComment.approval_request_id == id)
                .order_by(ApprovalComment.created_at)
            )
        ).scalars()
    )


@router.post(
    "/{id}/comment",
    response_model=ApprovalCommentRead,
    status_code=201,
    summary="Add a comment (requester, approvers and reviewers)",
)
async def add_comment(
    id: uuid.UUID,
    payload: ApprovalCommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("approval.read"),
) -> ApprovalComment:
    request = await get_approval(id, db, current_user)
    comment = ApprovalComment(
        organization_id=current_user.organization_id,
        approval_request_id=request.id,
        user_id=current_user.id,
        body=payload.body,
    )
    db.add(comment)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="APPROVAL_COMMENT_ADDED",
        entity_type="APPROVAL_REQUEST",
        entity_id=request.id,
        old_values=None,
        new_values={"comment_id": comment.id, "body": payload.body},
        event_type="approval.commented",
    )
    await db.commit()
    await db.refresh(comment)
    return comment
