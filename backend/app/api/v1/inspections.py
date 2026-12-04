"""
Receiving quality inspections as first-class records.

POST /inspections opens a PENDING inspection for a receipt; /pass, /fail and /quarantine
conclude it. /pass with batch details also accepts the receipt (materializing stock).
"""

import uuid

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, apply_update, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError
from app.models.receipt import Inspection
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.receipt import (
    AcceptReceiptRequest,
    InspectionFail,
    InspectionOpen,
    InspectionQuarantine,
    InspectionRead,
    InspectionUpdate,
)
from app.services.batch_service import BatchService
from app.services.receiving_service import ReceivingService

router = APIRouter(prefix="/inspections", tags=["Goods Receipts & Receiving Inspection"])


async def _inspection(
    db: AsyncSession, user: User, inspection_id: uuid.UUID, *, lock: bool = False
) -> Inspection:
    return await get_owned(
        db, Inspection, inspection_id, user.organization_id, label="Inspection", lock=lock
    )


async def _done(db: AsyncSession, inspection: Inspection) -> Inspection:
    await db.commit()
    await db.refresh(inspection)
    return inspection


@router.get("", response_model=PaginatedResponse[InspectionRead], summary="List inspections")
async def list_inspections(
    result: str | None = None,
    goods_receipt_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.read"),
) -> PaginatedResponse[InspectionRead]:
    stmt = select(Inspection).where(Inspection.organization_id == current_user.organization_id)
    if result:
        stmt = stmt.where(Inspection.result == result.upper())
    if goods_receipt_id:
        stmt = stmt.where(Inspection.goods_receipt_id == goods_receipt_id)
    if batch_id:
        stmt = stmt.where(Inspection.batch_id == batch_id)
    return await paginate(
        db,
        stmt,
        params,
        InspectionRead,
        sortable={"created_at": Inspection.created_at},
        default_sort=Inspection.created_at,
    )


@router.post(
    "",
    response_model=InspectionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Open an inspection",
)
async def open_inspection(
    payload: InspectionOpen,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> Inspection:
    inspection = await ReceivingService.open_inspection(
        db,
        current_user,
        payload.goods_receipt_id,
        inspection_type=payload.inspection_type,
        notes=payload.notes,
    )
    return await _done(db, inspection)


@router.get("/{inspection_id}", response_model=InspectionRead, summary="Get inspection")
async def get_inspection(
    inspection_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("receipt.read"),
) -> Inspection:
    return await _inspection(db, current_user, inspection_id)


@router.patch(
    "/{inspection_id}", response_model=InspectionRead, summary="Update an open inspection"
)
async def update_inspection(
    inspection_id: uuid.UUID,
    payload: InspectionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> Inspection:
    inspection = await _inspection(db, current_user, inspection_id, lock=True)
    if inspection.result != "PENDING":
        raise DomainError(
            "Concluded inspections are immutable.", code="INSPECTION_CLOSED", status_code=409
        )
    await apply_update(
        db,
        inspection,
        payload.model_dump(exclude_unset=True),
        actor=current_user,
        action="INSPECTION_UPDATED",
        entity_type="INSPECTION",
    )
    return await _done(db, inspection)


@router.post(
    "/{inspection_id}/pass",
    response_model=InspectionRead,
    summary="Pass inspection (optionally accept stock)",
)
async def pass_inspection(
    inspection_id: uuid.UUID,
    payload: AcceptReceiptRequest | None = Body(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> Inspection:
    inspection = await _inspection(db, current_user, inspection_id, lock=True)
    await ReceivingService.record_result(
        db,
        current_user,
        inspection.goods_receipt_id,
        result="PASSED",
        notes=None,
        inspection=inspection,
    )
    if payload is not None:
        await ReceivingService.accept(
            db, current_user, inspection.goods_receipt_id, payload, payload.accepted_quantities
        )
    return await _done(db, inspection)


@router.post(
    "/{inspection_id}/fail",
    response_model=InspectionRead,
    summary="Fail inspection (rejects the receipt)",
)
async def fail_inspection(
    inspection_id: uuid.UUID,
    payload: InspectionFail,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> Inspection:
    inspection = await _inspection(db, current_user, inspection_id, lock=True)
    await ReceivingService.record_result(
        db,
        current_user,
        inspection.goods_receipt_id,
        result="FAILED",
        notes=payload.reason,
        inspection=inspection,
    )
    return await _done(db, inspection)


@router.post(
    "/{inspection_id}/quarantine",
    response_model=InspectionRead,
    summary="Place the batch produced by this inspection on quarantine hold",
)
async def quarantine_from_inspection(
    inspection_id: uuid.UUID,
    payload: InspectionQuarantine,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform", "batch.quarantine"),
) -> Inspection:
    inspection = await _inspection(db, current_user, inspection_id, lock=True)
    if inspection.batch_id is None:
        raise DomainError(
            "This inspection has not produced a batch yet; accept the receipt first.",
            code="NO_BATCH_FOR_INSPECTION",
            status_code=409,
        )
    await BatchService.quarantine(
        db,
        current_user.organization_id,
        inspection.batch_id,
        actor_id=current_user.id,
        reason=payload.reason,
    )
    if inspection.result == "PASSED":
        inspection.result = "CONDITIONAL"
    inspection.notes = f"{inspection.notes or ''}\nQuarantined: {payload.reason}".strip()
    return await _done(db, inspection)
