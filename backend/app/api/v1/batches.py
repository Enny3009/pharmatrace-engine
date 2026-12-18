import hashlib
import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, get_owned, page_params, paginate
from app.api.deps import require
from app.core.context import get_request_id
from app.core.database import get_db
from app.core.exceptions import (
    AuthenticationFailed,
    DomainError,
    DuplicateRequest,
    ExpiredBatch,
    InvalidStateTransition,
    ResourceNotFound,
    SeparationOfDutiesViolation,
)
from app.core.security import verify_password_async
from app.core.state_machine import assert_transition, transition
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder
from app.models.receipt import GoodsReceipt, GoodsReceiptItem, Inspection
from app.models.signature import ElectronicSignature
from app.models.supplier import Supplier
from app.models.temperature import TemperatureExcursion, TemperatureRecord
from app.models.transfer import StockTransfer
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.batch import (
    BatchCreate,
    BatchGenealogy,
    BatchRead,
    BatchReleaseRequest,
    BatchReleaseResponse,
    BatchUpdate,
    SignedBatchActionResponse,
)
from app.schemas.common import PaginatedResponse
from app.schemas.inventory import StockMovementRead
from app.schemas.signature import ElectronicSignatureRead, SignedActionRequest
from app.schemas.temperature import TemperatureRecordRead
from app.services.audit_service import AuditService
from app.services.batch_service import BatchService
from app.services.ledger_service import LedgerService
from app.services.signature_service import SignatureService

router = APIRouter(prefix="/batches", tags=["Batches & 21 CFR Electronic Signatures"])


@router.get("", response_model=PaginatedResponse[BatchRead], summary="List batches")
async def list_batches(
    product_id: uuid.UUID | None = None,
    supplier_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    quality_status: str | None = None,
    release_status: str | None = None,
    batch_number: str | None = None,
    expiry_before: date | None = None,
    expiry_after: date | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.read"),
) -> PaginatedResponse[BatchRead]:
    stmt = select(Batch).where(Batch.organization_id == current_user.organization_id)
    if product_id:
        stmt = stmt.where(Batch.product_id == product_id)
    if supplier_id:
        stmt = stmt.where(Batch.supplier_id == supplier_id)
    if warehouse_id:
        stmt = stmt.where(
            Batch.id.in_(
                select(Inventory.batch_id)
                .join(StorageLocation, StorageLocation.id == Inventory.storage_location_id)
                .where(StorageLocation.warehouse_id == warehouse_id, Inventory.quantity_on_hand > 0)
            )
        )
    if quality_status:
        stmt = stmt.where(Batch.quality_status == quality_status.upper())
    if release_status:
        stmt = stmt.where(Batch.release_status == release_status.upper())
    if batch_number:
        stmt = stmt.where(Batch.batch_number.ilike(f"%{batch_number.strip()}%"))
    if expiry_before:
        stmt = stmt.where(Batch.expiry_date <= expiry_before)
    if expiry_after:
        stmt = stmt.where(Batch.expiry_date >= expiry_after)
    return await paginate(
        db,
        stmt,
        params,
        BatchRead,
        sortable={
            "expiry_date": Batch.expiry_date,
            "batch_number": Batch.batch_number,
            "created_at": Batch.created_at,
        },
        default_sort=Batch.created_at,
    )


@router.post(
    "",
    response_model=BatchRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a batch master",
)
async def create_batch(
    payload: BatchCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> Batch:
    org = current_user.organization_id
    await get_owned(db, Product, payload.product_id, org, label="Product")
    if payload.supplier_id:
        await get_owned(db, Supplier, payload.supplier_id, org, label="Supplier")
    number = payload.batch_number.strip().upper()
    clash = (
        await db.execute(
            select(Batch.id).where(
                Batch.product_id == payload.product_id, Batch.batch_number == number
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(
            f"Batch '{number}' already exists for this product.", code="BATCH_EXISTS"
        )
    batch = Batch(
        organization_id=org,
        product_id=payload.product_id,
        supplier_id=payload.supplier_id,
        batch_number=number,
        lot_number=payload.lot_number.strip().upper(),
        manufacturing_date=payload.manufacturing_date,
        expiry_date=payload.expiry_date,
        quantity_received=Decimal("0.0000"),
        quantity_available=Decimal("0.0000"),
        quality_status="PENDING",
        release_status="UNRELEASED",
        unit_cost=payload.unit_cost,
        currency=payload.currency.upper() if payload.currency else None,
        created_by=current_user.id,
    )
    db.add(batch)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=org,
        user_id=current_user.id,
        action="BATCH_CREATED",
        entity_type="BATCH",
        entity_id=batch.id,
        old_values=None,
        new_values={
            "batch_number": number,
            "lot_number": batch.lot_number,
            "expiry_date": batch.expiry_date,
        },
        event_type="batch.created",
    )
    await db.commit()
    await db.refresh(batch)
    return batch


@router.get("/{id}", response_model=BatchRead, summary="Get batch")
async def get_batch(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.read"),
) -> Batch:
    return await get_owned(db, Batch, id, current_user.organization_id, label="Batch")


@router.patch(
    "/{id}", response_model=BatchRead, summary="Correct batch master data (PENDING batches only)"
)
async def update_batch(
    id: uuid.UUID,
    payload: BatchUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inspection.perform"),
) -> Batch:
    batch = await BatchService.get_for_update(db, current_user.organization_id, id)
    if batch.quality_status != "PENDING":
        raise InvalidStateTransition(
            "Released or held batches are immutable; quarantine and re-inspect instead.",
            code="BATCH_NOT_EDITABLE",
            details={"current_status": batch.quality_status},
        )
    changes = payload.model_dump(exclude_unset=True, exclude={"reason"})
    if "currency" in changes and changes["currency"]:
        changes["currency"] = changes["currency"].upper()
    if "lot_number" in changes and changes["lot_number"]:
        changes["lot_number"] = changes["lot_number"].strip().upper()
    mfg = changes.get("manufacturing_date", batch.manufacturing_date)
    exp = changes.get("expiry_date", batch.expiry_date)
    if exp <= mfg:
        raise DomainError(
            "The expiry date must be after the manufacturing date.", code="INVALID_DATES"
        )
    diff = {k: v for k, v in changes.items() if getattr(batch, k) != v}
    if diff:
        old = {k: getattr(batch, k) for k in diff}
        for key, value in diff.items():
            setattr(batch, key, value)
        await LedgerService.record(
            db,
            organization_id=current_user.organization_id,
            user_id=current_user.id,
            action="BATCH_MASTER_CORRECTED",
            entity_type="BATCH",
            entity_id=batch.id,
            old_values=old,
            new_values={**diff, "reason": payload.reason},
            event_type="batch.updated",
        )
    await db.commit()
    await db.refresh(batch)
    return batch


async def _signed_action(
    db: AsyncSession,
    request: Request,
    user: User,
    batch_id: uuid.UUID,
    payload: SignedActionRequest,
    *,
    allowed: set[str],
    action,  # noqa: ANN001
) -> SignedBatchActionResponse:
    batch = await BatchService.get_for_update(db, user.organization_id, batch_id)
    signature = await SignatureService.sign(
        db,
        request,
        user,
        entity_type="BATCH",
        entity_id=batch.id,
        meaning=payload.signature_meaning.value,
        allowed_meanings=allowed,
        reauth_password=payload.reauth_password,
        snapshot={
            "batch_number": batch.batch_number,
            "lot_number": batch.lot_number,
            "quality_status_before": batch.quality_status,
            "quantity_available": batch.quantity_available,
            "reason": payload.reason,
        },
    )
    batch = await action(batch)
    await db.commit()
    await db.refresh(batch)
    await db.refresh(signature)
    return SignedBatchActionResponse(
        batch=BatchRead.model_validate(batch),
        signature=ElectronicSignatureRead.model_validate(signature),
    )


@router.post(
    "/{id}/quarantine",
    response_model=SignedBatchActionResponse,
    summary="Quarantine hold (e-signature)",
)
async def quarantine_batch(
    id: uuid.UUID,
    payload: SignedActionRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.quarantine"),
) -> SignedBatchActionResponse:
    async def act(batch: Batch) -> Batch:
        return await BatchService.quarantine(
            db,
            current_user.organization_id,
            batch.id,
            actor_id=current_user.id,
            reason=payload.reason,
        )

    return await _signed_action(
        db, request, current_user, id, payload, allowed={"QUARANTINE_HOLD"}, action=act
    )


@router.post(
    "/{id}/lift-quarantine",
    response_model=SignedBatchActionResponse,
    summary="Lift quarantine hold back to PENDING (still requires a new release)",
)
async def lift_quarantine(
    id: uuid.UUID,
    payload: SignedActionRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.quarantine"),
) -> SignedBatchActionResponse:
    async def act(batch: Batch) -> Batch:
        return await BatchService.lift_quarantine(
            db,
            current_user.organization_id,
            batch.id,
            actor_id=current_user.id,
            reason=payload.reason,
        )

    return await _signed_action(
        db,
        request,
        current_user,
        id,
        payload,
        allowed={"QUARANTINE_RELEASE", "VERIFIED"},
        action=act,
    )


@router.post(
    "/{id}/recall",
    response_model=SignedBatchActionResponse,
    summary="Recall batch (e-signature, terminal)",
)
async def recall_batch(
    id: uuid.UUID,
    payload: SignedActionRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.recall"),
) -> SignedBatchActionResponse:
    async def act(batch: Batch) -> Batch:
        return await BatchService.block(
            db,
            current_user.organization_id,
            batch.id,
            actor_id=current_user.id,
            target="RECALLED",
            reason=payload.reason,
        )

    return await _signed_action(
        db, request, current_user, id, payload, allowed={"RECALL"}, action=act
    )


@router.post(
    "/{id}/reject",
    response_model=SignedBatchActionResponse,
    summary="Reject batch (e-signature, terminal)",
)
async def reject_batch(
    id: uuid.UUID,
    payload: SignedActionRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.quarantine"),
) -> SignedBatchActionResponse:
    async def act(batch: Batch) -> Batch:
        return await BatchService.block(
            db,
            current_user.organization_id,
            batch.id,
            actor_id=current_user.id,
            target="REJECTED",
            reason=payload.reason,
        )

    return await _signed_action(
        db, request, current_user, id, payload, allowed={"REJECTION"}, action=act
    )


@router.get(
    "/{id}/movements",
    response_model=PaginatedResponse[StockMovementRead],
    summary="Batch movement history",
)
async def batch_movements(
    id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[StockMovementRead]:
    await get_owned(db, Batch, id, current_user.organization_id, label="Batch")
    stmt = select(StockMovement).where(StockMovement.batch_id == id)
    return await paginate(
        db,
        stmt,
        params,
        StockMovementRead,
        sortable={"created_at": StockMovement.created_at},
        default_sort=StockMovement.created_at,
    )


async def _batch_location_ids(db: AsyncSession, batch_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        (
            await db.execute(
                select(StockMovement.storage_location_id)
                .where(StockMovement.batch_id == batch_id)
                .distinct()
            )
        ).scalars()
    )


@router.get(
    "/{id}/temperature",
    response_model=PaginatedResponse[TemperatureRecordRead],
    summary="Temperature history of every location that has held this batch",
)
async def batch_temperature(
    id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> PaginatedResponse[TemperatureRecordRead]:
    batch = await get_owned(db, Batch, id, current_user.organization_id, label="Batch")
    locations = await _batch_location_ids(db, batch.id)
    stmt = select(TemperatureRecord).where(
        TemperatureRecord.organization_id == current_user.organization_id,
        TemperatureRecord.storage_location_id.in_(locations),
        TemperatureRecord.recorded_at >= batch.created_at,
    )
    return await paginate(
        db,
        stmt,
        params,
        TemperatureRecordRead,
        sortable={"recorded_at": TemperatureRecord.recorded_at},
        default_sort=TemperatureRecord.recorded_at,
    )


@router.get(
    "/{id}/genealogy",
    response_model=BatchGenealogy,
    summary="Full traceability record (recall readiness)",
)
async def batch_genealogy(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.read"),
) -> BatchGenealogy:
    org = current_user.organization_id
    batch = await get_owned(db, Batch, id, org, label="Batch")
    product = (await db.execute(select(Product).where(Product.id == batch.product_id))).scalar_one()
    supplier = (
        (
            await db.execute(select(Supplier).where(Supplier.id == batch.supplier_id))
        ).scalar_one_or_none()
        if batch.supplier_id
        else None
    )
    receipts = (
        await db.execute(
            select(GoodsReceipt, PurchaseOrder.po_number, GoodsReceiptItem.quantity_accepted)
            .join(GoodsReceiptItem, GoodsReceiptItem.goods_receipt_id == GoodsReceipt.id)
            .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.purchase_order_id)
            .where(GoodsReceiptItem.batch_id == batch.id)
        )
    ).all()
    inspections = (
        (await db.execute(select(Inspection).where(Inspection.batch_id == batch.id)))
        .scalars()
        .all()
    )
    signatures = (
        (
            await db.execute(
                select(ElectronicSignature)
                .where(
                    ElectronicSignature.entity_type == "BATCH",
                    ElectronicSignature.entity_id == batch.id,
                )
                .order_by(ElectronicSignature.signature_timestamp)
            )
        )
        .scalars()
        .all()
    )
    locations = (
        await db.execute(
            select(Inventory, StorageLocation.code, Warehouse.code)
            .join(StorageLocation, StorageLocation.id == Inventory.storage_location_id)
            .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
            .where(Inventory.batch_id == batch.id, Inventory.quantity_on_hand > 0)
        )
    ).all()
    summary = (
        await db.execute(
            select(StockMovement.movement_type, func.sum(StockMovement.quantity))
            .where(StockMovement.batch_id == batch.id)
            .group_by(StockMovement.movement_type)
        )
    ).all()
    transfers = (
        (await db.execute(select(StockTransfer).where(StockTransfer.batch_id == batch.id)))
        .scalars()
        .all()
    )
    location_ids = await _batch_location_ids(db, batch.id)
    excursions = (
        (
            await db.execute(
                select(TemperatureExcursion).where(
                    TemperatureExcursion.storage_location_id.in_(location_ids),
                    TemperatureExcursion.started_at >= batch.created_at,
                )
            )
        )
        .scalars()
        .all()
    )

    return BatchGenealogy(
        batch=BatchRead.model_validate(batch),
        product={
            "id": str(product.id),
            "sku": product.sku,
            "name": product.name,
            "storage_type": product.storage_type,
        },
        supplier={"id": str(supplier.id), "code": supplier.supplier_code, "name": supplier.name}
        if supplier
        else None,
        receipts=[
            {
                "receipt_id": str(r.id),
                "receipt_number": r.receipt_number,
                "purchase_order": po_number,
                "received_by": str(r.received_by),
                "received_at": r.received_at.isoformat(),
                "quantity_accepted": str(qty),
            }
            for r, po_number, qty in receipts
        ],
        inspections=[
            {
                "id": str(i.id),
                "result": i.result,
                "inspector_id": str(i.inspector_id),
                "inspected_at": i.inspected_at.isoformat() if i.inspected_at else None,
            }
            for i in inspections
        ],
        signatures=[
            {
                "id": str(s.id),
                "meaning": s.signature_meaning,
                "user_id": str(s.user_id),
                "signer_name": s.signer_name,
                "reason": s.reason,
                "signed_at": s.signature_timestamp.isoformat(),
                "hash": s.snapshot_payload_hash,
            }
            for s in signatures
        ],
        current_locations=[
            {
                "warehouse": wh,
                "location": loc,
                "quantity_on_hand": str(inv.quantity_on_hand),
                "quantity_quarantined": str(inv.quantity_quarantined),
            }
            for inv, loc, wh in locations
        ],
        movement_summary={mtype: str(total) for mtype, total in summary},
        transfers=[
            {
                "id": str(t.id),
                "status": t.status,
                "quantity": str(t.quantity),
                "from": str(t.source_location_id),
                "to": str(t.destination_location_id),
            }
            for t in transfers
        ],
        excursions=[
            {
                "id": str(e.id),
                "severity": e.severity,
                "status": e.status,
                "observed_temperature": str(e.observed_temperature),
                "started_at": e.started_at.isoformat(),
            }
            for e in excursions
        ],
    )


@router.post(
    "/{id}/release",
    response_model=BatchReleaseResponse,
    summary="Execute 21 CFR Part 11 Electronic Dual-Auth Batch Release",
)
async def release_batch(
    id: uuid.UUID,
    payload: BatchReleaseRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.release"),
) -> BatchReleaseResponse:
    # 1. Interactive Dual-Factor Password Re-authentication (§ 11.200)
    if not await verify_password_async(payload.reauth_password, current_user.password_hash):
        # Append security violation audit entry
        await AuditService.append_audit_entry(
            db=db,
            organization_id=current_user.organization_id,
            user_id=current_user.id,
            action="UNAUTHORIZED_SIGNATURE_ATTEMPT",
            entity_type="BATCH",
            entity_id=id,
            old_values=None,
            new_values={"error": "Interactive password re-authentication failed."},
            request_id=get_request_id(),
        )
        await db.commit()
        raise AuthenticationFailed(
            "Electronic signature authentication failed. Invalid password credentials.",
            code="SIGNATURE_REAUTH_FAILED",
        )

    # 2. Fetch Batch Master
    stmt = (
        select(Batch)
        .where(
            Batch.id == id,
            Batch.organization_id == current_user.organization_id,
        )
        .with_for_update()
    )
    result = await db.execute(stmt)
    batch = result.scalar_one_or_none()
    if batch is None:
        raise ResourceNotFound("Batch not found.")

    if payload.signature_meaning.value not in ("FINAL_RELEASE", "QC_APPROVED"):
        raise InvalidStateTransition(
            "A batch release must be signed with meaning FINAL_RELEASE or QC_APPROVED.",
            code="INVALID_SIGNATURE_MEANING",
            details={"provided": payload.signature_meaning.value},
        )

    # 3. Release is only legal from PENDING (post-inspection) or QUARANTINED (post-investigation).
    if batch.release_status == "RELEASED":
        raise InvalidStateTransition(
            f"Batch '{batch.batch_number}' is already released.",
            details={"current_status": batch.quality_status, "release_status": "RELEASED"},
        )
    assert_transition("BATCH", batch.quality_status, "APPROVED")
    if batch.expiry_date <= date.today():
        raise ExpiredBatch(f"Batch '{batch.batch_number}' is expired and cannot be released.")

    # 4. Separation of Duties: whoever created the batch (inspector) or physically received the
    # goods that produced it can never sign its final release. No role is exempt.
    stmt_receivers = (
        select(GoodsReceipt.received_by)
        .join(
            StockMovement,
            (StockMovement.reference_id == GoodsReceipt.id)
            & (StockMovement.reference_type == "GOODS_RECEIPT"),
        )
        .where(
            StockMovement.batch_id == batch.id,
            GoodsReceipt.organization_id == current_user.organization_id,
        )
    )
    receiver_ids = set((await db.execute(stmt_receivers)).scalars().all())
    if current_user.id in receiver_ids or current_user.id == batch.created_by:
        await AuditService.append_audit_entry(
            db=db,
            organization_id=current_user.organization_id,
            user_id=current_user.id,
            action="SOD_VIOLATION_BLOCKED",
            entity_type="BATCH",
            entity_id=batch.id,
            old_values=None,
            new_values={"attempted_action": "BATCH_FINAL_RELEASE"},
            request_id=get_request_id(),
        )
        await db.commit()
        role = (
            "received the goods for this batch"
            if current_user.id in receiver_ids
            else "inspected and accepted this batch"
        )
        raise SeparationOfDutiesViolation(
            f"Separation of duties: you {role}, so another person must sign its final release."
        )

    old_values = {
        "quality_status": batch.quality_status,
        "release_status": batch.release_status,
    }

    # 5. Compute State Snapshot SHA-256 Digest (§ 11.50 / § 11.70 signature-record linking).
    # The digest binds WHO signed, WHAT it meant, WHEN, and the exact record state signed.
    signed_at = datetime.now(UTC)
    snapshot_data = {
        "batch_id": str(batch.id),
        "batch_number": batch.batch_number,
        "lot_number": batch.lot_number,
        "product_id": str(batch.product_id),
        "manufacturing_date": batch.manufacturing_date.isoformat(),
        "expiry_date": batch.expiry_date.isoformat(),
        "quantity_available": str(batch.quantity_available),
        "quality_status_before": batch.quality_status,
        "release_notes": payload.release_notes,
        "signer_id": str(current_user.id),
        "signer_name": f"{current_user.first_name} {current_user.last_name}",
        "signature_meaning": payload.signature_meaning.value,
        "signed_at": signed_at.isoformat(),
    }
    snapshot_hash = hashlib.sha256(
        json.dumps(snapshot_data, sort_keys=True).encode("utf-8")
    ).hexdigest()

    client_ip = request.client.host if request.client else "127.0.0.1"

    # 6. Persist Electronic Signature Record
    sig = ElectronicSignature(
        organization_id=current_user.organization_id,
        entity_type="BATCH",
        entity_id=batch.id,
        user_id=current_user.id,
        signature_meaning=payload.signature_meaning.value,
        snapshot_payload_hash=snapshot_hash,
        signature_timestamp=signed_at,
        ip_address=client_ip,
        signer_name=snapshot_data["signer_name"],
        reason=payload.release_notes,
    )
    db.add(sig)

    # 7. Mutate Batch State
    transition("BATCH", batch, "APPROVED", field="quality_status")
    batch.release_status = "RELEASED"
    await db.flush()

    # 8. Hash-chained audit entry + outbox event, same ACID transaction.
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="BATCH_FINAL_RELEASE_21CFR",
        entity_type="BATCH",
        entity_id=batch.id,
        old_values=old_values,
        new_values={
            "quality_status": batch.quality_status,
            "release_status": batch.release_status,
            "signature_id": sig.id,
            "signature_meaning": sig.signature_meaning,
            "snapshot_hash": snapshot_hash,
        },
        event_type="batch.released",
        event_payload={
            "batch_id": batch.id,
            "batch_number": batch.batch_number,
            "signature_id": sig.id,
            "signed_by": current_user.id,
        },
    )

    await db.commit()
    await db.refresh(batch)
    await db.refresh(sig)

    return BatchReleaseResponse(
        batch=BatchRead.model_validate(batch),
        signature=ElectronicSignatureRead.model_validate(sig),
    )
