"""
Stock transfers between storage locations.

PENDING --approve (2nd person)--> APPROVED --start--> IN_TRANSIT --complete--> COMPLETED
   \\--cancel--> CANCELLED             \\--complete (direct move)--> COMPLETED

Services flush but never commit; the API layer owns the transaction.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BatchNotAvailable,
    DomainError,
    ExpiredBatch,
    InsufficientInventory,
    QuarantinedBatch,
    ResourceNotFound,
    SeparationOfDutiesViolation,
)
from app.core.redis import DistributedLock
from app.core.state_machine import transition
from app.models.approval import ApprovalRequest
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.transfer import StockTransfer
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.transfer import StockTransferCreate
from app.services.approval_service import ApprovalService
from app.services.ledger_service import LedgerService
from app.services.rule_service import RuleService


async def assert_transfer_allowed(db: AsyncSession, batch: Batch) -> None:
    """
    Moving stock between locations is governed by the QUARANTINE_TRANSFER_BLOCK rule: batches in
    a blocked state cannot be moved. Moving held stock never makes it usable; issuing it is
    always refused (see ``assert_batch_issuable``).
    """
    held: list[str] = []
    if batch.quality_status in ("QUARANTINED", "RECALLED", "REJECTED", "EXPIRED"):
        held.append(batch.quality_status)
    if batch.expiry_date <= date.today() and "EXPIRED" not in held:
        held.append("EXPIRED")
    if not held and (batch.quality_status != "APPROVED" or batch.release_status != "RELEASED"):
        held.append("PENDING")
    if not held:
        return
    rule = await RuleService.effective(db, batch.organization_id, "QUARANTINE_TRANSFER_BLOCK")
    blocked = [h for h in held if rule is not None and h in rule.config.get("statuses", [])]
    if not blocked:
        return
    state, details = blocked[0], {"batch_id": str(batch.id)}
    if state == "QUARANTINED":
        raise QuarantinedBatch(
            f"Batch '{batch.batch_number}' is quarantined and cannot be transferred.",
            details=details,
        )
    if state == "EXPIRED" and batch.quality_status != "EXPIRED":
        raise ExpiredBatch(
            f"Batch '{batch.batch_number}' expired on {batch.expiry_date.isoformat()} "
            "and cannot be transferred.",
            details={**details, "expiry_date": batch.expiry_date.isoformat()},
        )
    if state == "PENDING":
        raise BatchNotAvailable(
            f"Batch '{batch.batch_number}' has not been QA-released and cannot be transferred.",
            code="BATCH_NOT_RELEASED",
            details=details,
        )
    raise BatchNotAvailable(
        f"Batch '{batch.batch_number}' is {state} and cannot be transferred.",
        code=f"BATCH_{state}",
        details=details,
    )


async def _tenant_location(
    db: AsyncSession, organization_id: uuid.UUID, location_id: uuid.UUID
) -> StorageLocation:
    loc = (
        await db.execute(
            select(StorageLocation)
            .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
            .where(StorageLocation.id == location_id, Warehouse.organization_id == organization_id)
        )
    ).scalar_one_or_none()
    if loc is None:
        raise ResourceNotFound(
            "Storage location not found.", details={"location_id": str(location_id)}
        )
    if loc.status != "ACTIVE":
        raise DomainError("Storage location is not active.", code="LOCATION_INACTIVE")
    return loc


class TransferService:
    @staticmethod
    async def _get_for_update(
        db: AsyncSession, org_id: uuid.UUID, transfer_id: uuid.UUID
    ) -> StockTransfer:
        transfer = (
            await db.execute(
                select(StockTransfer)
                .where(StockTransfer.id == transfer_id, StockTransfer.organization_id == org_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if transfer is None:
            raise ResourceNotFound("Transfer not found.")
        return transfer

    @staticmethod
    async def _record(
        db: AsyncSession,
        user: User,
        transfer: StockTransfer,
        action: str,
        previous: str | None,
        event: str,
        **extra: object,
    ) -> None:
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action=action,
            entity_type="TRANSFER",
            entity_id=transfer.id,
            old_values={"status": previous} if previous else None,
            new_values={"status": transfer.status, "quantity": transfer.quantity, **extra},
            event_type=event,
        )

    @classmethod
    async def create_transfer(
        cls, db: AsyncSession, user: User, payload: StockTransferCreate
    ) -> StockTransfer:
        org = user.organization_id
        if payload.source_location_id == payload.destination_location_id:
            raise DomainError(
                "Source and destination locations must be distinct.", code="INVALID_TRANSFER"
            )

        await _tenant_location(db, org, payload.source_location_id)
        dst = await _tenant_location(db, org, payload.destination_location_id)

        batch = (
            await db.execute(
                select(Batch).where(
                    Batch.id == payload.batch_id,
                    Batch.organization_id == org,
                    Batch.product_id == payload.product_id,
                )
            )
        ).scalar_one_or_none()
        if batch is None:
            raise ResourceNotFound("Batch not found for this product.")
        await assert_transfer_allowed(db, batch)

        transfer = StockTransfer(
            organization_id=org,
            product_id=payload.product_id,
            batch_id=payload.batch_id,
            source_location_id=payload.source_location_id,
            destination_location_id=payload.destination_location_id,
            quantity=payload.quantity,
            notes=payload.notes,
            requested_by=user.id,
            status="PENDING",
        )
        db.add(transfer)
        await db.flush()
        approval = await ApprovalService.open_request(
            db,
            organization_id=org,
            request_type="STOCK_TRANSFER",
            reference_id=transfer.id,
            requested_by=user.id,
        )
        await cls._record(
            db,
            user,
            transfer,
            "STOCK_TRANSFER_REQUESTED",
            None,
            "inventory.transfer_requested",
            batch_id=batch.id,
            source_location_id=payload.source_location_id,
            destination_location_id=payload.destination_location_id,
            destination_temperature_zone=dst.temperature_zone,
            approval_request_id=approval.id,
        )
        return transfer

    @classmethod
    async def approve(
        cls, db: AsyncSession, user: User, transfer_id: uuid.UUID, *, comments: str | None = None
    ) -> StockTransfer:
        transfer = await cls._get_for_update(db, user.organization_id, transfer_id)
        if transfer.requested_by == user.id:
            raise SeparationOfDutiesViolation(
                "Separation of Duties violation: the requester cannot approve their own transfer."
            )
        previous = transition("STOCK_TRANSFER", transfer, "APPROVED")
        transfer.approved_by = user.id
        await ApprovalService.close_pending_for(
            db,
            organization_id=user.organization_id,
            reference_id=transfer.id,
            decided_by=user.id,
            approved=True,
            comments=comments,
        )
        await cls._record(
            db, user, transfer, "STOCK_TRANSFER_APPROVED", previous, "inventory.transfer_approved"
        )
        return transfer

    @classmethod
    async def start(cls, db: AsyncSession, user: User, transfer_id: uuid.UUID) -> StockTransfer:
        transfer = await cls._get_for_update(db, user.organization_id, transfer_id)
        previous = transition("STOCK_TRANSFER", transfer, "IN_TRANSIT")
        await cls._record(
            db, user, transfer, "STOCK_TRANSFER_STARTED", previous, "inventory.transfer_started"
        )
        return transfer

    @classmethod
    async def cancel(
        cls, db: AsyncSession, user: User, transfer_id: uuid.UUID, *, reason: str
    ) -> StockTransfer:
        transfer = await cls._get_for_update(db, user.organization_id, transfer_id)
        previous = transition("STOCK_TRANSFER", transfer, "CANCELLED")
        if previous == "PENDING":
            if transfer.requested_by == user.id:
                # Requester withdrawing their own request: close the approval without a decision.
                pending = (
                    await db.execute(
                        select(ApprovalRequest).where(
                            ApprovalRequest.reference_id == transfer.id,
                            ApprovalRequest.status == "PENDING",
                        )
                    )
                ).scalar_one_or_none()
                if pending is not None:
                    transition("APPROVAL_REQUEST", pending, "REJECTED")
                    pending.comments = f"Withdrawn by requester: {reason}"
                    pending.rejected_at = datetime.now(UTC)
            else:
                await ApprovalService.close_pending_for(
                    db,
                    organization_id=user.organization_id,
                    reference_id=transfer.id,
                    decided_by=user.id,
                    approved=False,
                    comments=reason,
                )
        await cls._record(
            db,
            user,
            transfer,
            "STOCK_TRANSFER_CANCELLED",
            previous,
            "inventory.transfer_cancelled",
            reason=reason,
        )
        return transfer

    @classmethod
    async def complete_transfer(
        cls,
        db: AsyncSession,
        redis: aioredis.Redis,
        user: User,
        transfer_id: uuid.UUID,
    ) -> StockTransfer:
        org = user.organization_id
        transfer = await cls._get_for_update(db, org, transfer_id)
        previous = transition("STOCK_TRANSFER", transfer, "COMPLETED")

        # Lock both locations in a globally consistent order to rule out deadlocks.
        lock_keys = sorted(
            [
                f"location:{transfer.source_location_id}",
                f"location:{transfer.destination_location_id}",
            ]
        )
        async with DistributedLock(redis, lock_keys[0]), DistributedLock(redis, lock_keys[1]):
            batch = (
                await db.execute(
                    select(Batch).where(Batch.id == transfer.batch_id).with_for_update()
                )
            ).scalar_one()
            await assert_transfer_allowed(db, batch)

            def _inv_stmt(location_id: uuid.UUID):  # noqa: ANN202
                return (
                    select(Inventory)
                    .where(
                        Inventory.organization_id == org,
                        Inventory.product_id == transfer.product_id,
                        Inventory.batch_id == transfer.batch_id,
                        Inventory.storage_location_id == location_id,
                    )
                    .with_for_update()
                )

            src_inv = (
                await db.execute(_inv_stmt(transfer.source_location_id))
            ).scalar_one_or_none()
            if src_inv is None or src_inv.quantity_available < transfer.quantity:
                raise InsufficientInventory(
                    "Insufficient available stock at source location.",
                    details={
                        "requested": str(transfer.quantity),
                        "available": str(src_inv.quantity_available if src_inv else Decimal("0")),
                    },
                )

            dst_inv = (
                await db.execute(_inv_stmt(transfer.destination_location_id))
            ).scalar_one_or_none()
            if dst_inv is None:
                dst_inv = Inventory(
                    organization_id=org,
                    product_id=transfer.product_id,
                    batch_id=transfer.batch_id,
                    storage_location_id=transfer.destination_location_id,
                    quantity_on_hand=Decimal("0.0000"),
                    quantity_reserved=Decimal("0.0000"),
                    quantity_available=Decimal("0.0000"),
                    quantity_damaged=Decimal("0.0000"),
                    quantity_quarantined=Decimal("0.0000"),
                )
                db.add(dst_inv)
                await db.flush()

            src_before, dst_before = src_inv.quantity_on_hand, dst_inv.quantity_on_hand
            src_inv.quantity_on_hand -= transfer.quantity
            src_inv.quantity_available = src_inv.quantity_on_hand - src_inv.quantity_reserved
            dst_inv.quantity_on_hand += transfer.quantity
            dst_inv.quantity_available = dst_inv.quantity_on_hand - dst_inv.quantity_reserved
            # Held stock stays held at its new location.
            held = min(transfer.quantity, src_inv.quantity_quarantined)
            src_inv.quantity_quarantined -= held
            dst_inv.quantity_quarantined += held

            common = {
                "organization_id": org,
                "product_id": transfer.product_id,
                "batch_id": transfer.batch_id,
                "movement_type": "TRANSFER",
                "reference_type": "STOCK_TRANSFER",
                "reference_id": transfer.id,
                "performed_by": user.id,
            }
            db.add_all(
                [
                    StockMovement(
                        **common,
                        inventory_id=src_inv.id,
                        storage_location_id=transfer.source_location_id,
                        quantity=-transfer.quantity,
                        reason=f"Transfer out to location {transfer.destination_location_id}",
                    ),
                    StockMovement(
                        **common,
                        inventory_id=dst_inv.id,
                        storage_location_id=transfer.destination_location_id,
                        quantity=transfer.quantity,
                        reason=f"Transfer in from location {transfer.source_location_id}",
                    ),
                ]
            )
            transfer.completed_at = datetime.now(UTC)
            transfer.completed_by = user.id
            await db.flush()

            await cls._record(
                db,
                user,
                transfer,
                "STOCK_TRANSFER_COMPLETED",
                previous,
                "inventory.transferred",
                source_on_hand_before=src_before,
                source_on_hand_after=src_inv.quantity_on_hand,
                destination_on_hand_before=dst_before,
                destination_on_hand_after=dst_inv.quantity_on_hand,
            )
        return transfer
