"""
Stock returns and write-offs.

Both use the same three-layer concurrency guard as issuance (Redis lock, row lock, version
check) and write movement + hash-chained audit + outbox event in one transaction.
Write-offs additionally require a 21 CFR Part 11 electronic signature (created by the caller
via ``SignatureService`` in the same transaction, referenced by the movement).

Services flush but never commit; the API layer owns the transaction.
"""

import uuid
from decimal import Decimal

import redis.asyncio as aioredis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BatchNotAvailable,
    ConcurrencyConflict,
    InsufficientInventory,
    ResourceNotFound,
)
from app.core.redis import DistributedLock
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.inventory import StockReturnRequest, StockWriteOffRequest
from app.services.ledger_service import LedgerService

ZERO = Decimal("0")


class StockReturnService:
    @staticmethod
    async def return_stock(
        db: AsyncSession, redis: aioredis.Redis, user: User, payload: StockReturnRequest
    ) -> StockMovement:
        org = user.organization_id
        issue = (
            await db.execute(
                select(StockMovement).where(
                    StockMovement.id == payload.issue_movement_id,
                    StockMovement.organization_id == org,
                    StockMovement.movement_type == "ISSUE",
                )
            )
        ).scalar_one_or_none()
        if issue is None:
            raise ResourceNotFound("Issue movement not found.")

        async with DistributedLock(redis, f"return:{issue.id}", ttl_seconds=10):
            already = (
                await db.execute(
                    select(func.coalesce(func.sum(StockMovement.quantity), 0)).where(
                        StockMovement.movement_type == "RETURN",
                        StockMovement.reference_type == "STOCK_ISSUE",
                        StockMovement.reference_id == issue.id,
                    )
                )
            ).scalar_one()
            if payload.quantity > issue.quantity - already:
                raise InsufficientInventory(
                    "Return exceeds the quantity still outstanding on the original issue.",
                    code="RETURN_EXCEEDS_ISSUE",
                    details={"issued": str(issue.quantity), "already_returned": str(already)},
                )

            batch = (
                await db.execute(select(Batch).where(Batch.id == issue.batch_id).with_for_update())
            ).scalar_one()
            if batch.quality_status in ("RECALLED", "REJECTED", "EXPIRED"):
                raise BatchNotAvailable(
                    f"Batch {batch.batch_number} is {batch.quality_status}; returned units must be destroyed.",
                    code=f"BATCH_{batch.quality_status}",
                )

            location_id = payload.storage_location_id or issue.storage_location_id
            location = (
                await db.execute(
                    select(StorageLocation)
                    .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
                    .where(StorageLocation.id == location_id, Warehouse.organization_id == org)
                )
            ).scalar_one_or_none()
            if location is None:
                raise ResourceNotFound("Storage location not found.")

            inventory = (
                await db.execute(
                    select(Inventory)
                    .where(
                        Inventory.product_id == issue.product_id,
                        Inventory.batch_id == issue.batch_id,
                        Inventory.storage_location_id == location_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if inventory is None:
                inventory = Inventory(
                    organization_id=org,
                    product_id=issue.product_id,
                    batch_id=issue.batch_id,
                    storage_location_id=location_id,
                    quantity_on_hand=ZERO,
                    quantity_reserved=ZERO,
                    quantity_available=ZERO,
                    quantity_damaged=ZERO,
                    quantity_quarantined=ZERO,
                )
                db.add(inventory)
                await db.flush()

            before = inventory.quantity_on_hand
            inventory.quantity_on_hand += payload.quantity
            inventory.quantity_available = inventory.quantity_on_hand - inventory.quantity_reserved
            batch.quantity_available += payload.quantity

            movement = StockMovement(
                organization_id=org,
                inventory_id=inventory.id,
                product_id=issue.product_id,
                batch_id=issue.batch_id,
                storage_location_id=location_id,
                movement_type="RETURN",
                quantity=payload.quantity,
                reference_type="STOCK_ISSUE",
                reference_id=issue.id,
                reason=payload.reason,
                performed_by=user.id,
            )
            db.add(movement)
            await db.flush()
            await LedgerService.record(
                db,
                organization_id=org,
                user_id=user.id,
                action="STOCK_RETURNED",
                entity_type="INVENTORY",
                entity_id=inventory.id,
                old_values={"quantity_on_hand": before},
                new_values={
                    "quantity_on_hand": inventory.quantity_on_hand,
                    "returned": payload.quantity,
                    "issue_movement_id": issue.id,
                    "movement_id": movement.id,
                    "reason": payload.reason,
                },
                event_type="inventory.returned",
            )
            return movement


class WriteOffService:
    MOVEMENT = {
        "DAMAGE": "DAMAGE",
        "EXPIRY": "EXPIRY",
        "RECALL": "RECALL",
        "DESTRUCTION": "WRITE_OFF",
    }

    @classmethod
    async def write_off(
        cls,
        db: AsyncSession,
        redis: aioredis.Redis,
        user: User,
        payload: StockWriteOffRequest,
        signature_id: uuid.UUID,
    ) -> StockMovement:
        org = user.organization_id
        async with DistributedLock(redis, f"inventory:{payload.inventory_id}", ttl_seconds=10):
            inventory = (
                await db.execute(
                    select(Inventory)
                    .where(Inventory.id == payload.inventory_id, Inventory.organization_id == org)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if inventory is None:
                raise ResourceNotFound("Inventory record not found.")
            if (
                payload.expected_version is not None
                and inventory.version != payload.expected_version
            ):
                raise ConcurrencyConflict(
                    "Inventory changed since it was read. Re-read and retry.",
                    details={
                        "expected_version": payload.expected_version,
                        "current_version": inventory.version,
                    },
                )
            removable = inventory.quantity_on_hand - inventory.quantity_reserved
            if payload.quantity > removable:
                raise InsufficientInventory(
                    "Write-off exceeds unreserved stock on hand.",
                    details={
                        "requested": str(payload.quantity),
                        "unreserved_on_hand": str(removable),
                    },
                )
            batch = (
                await db.execute(
                    select(Batch).where(Batch.id == inventory.batch_id).with_for_update()
                )
            ).scalar_one()

            old = {
                "quantity_on_hand": inventory.quantity_on_hand,
                "quantity_quarantined": inventory.quantity_quarantined,
                "version": inventory.version,
            }
            from_quarantine = min(payload.quantity, inventory.quantity_quarantined)
            inventory.quantity_on_hand -= payload.quantity
            inventory.quantity_quarantined -= from_quarantine
            inventory.quantity_available = inventory.quantity_on_hand - inventory.quantity_reserved
            if payload.category.value == "DAMAGE":
                inventory.quantity_damaged += payload.quantity
            batch.quantity_available = max(batch.quantity_available - payload.quantity, ZERO)
            batch.quantity_quarantined = max(
                (batch.quantity_quarantined or ZERO) - from_quarantine, ZERO
            )

            movement = StockMovement(
                organization_id=org,
                inventory_id=inventory.id,
                product_id=inventory.product_id,
                batch_id=inventory.batch_id,
                storage_location_id=inventory.storage_location_id,
                movement_type=cls.MOVEMENT[payload.category.value],
                quantity=payload.quantity,
                reference_type="WRITE_OFF",
                reference_id=signature_id,
                reason=payload.reason,
                performed_by=user.id,
            )
            db.add(movement)
            await db.flush()
            await LedgerService.record(
                db,
                organization_id=org,
                user_id=user.id,
                action="STOCK_WRITTEN_OFF",
                entity_type="INVENTORY",
                entity_id=inventory.id,
                old_values=old,
                new_values={
                    "quantity_on_hand": inventory.quantity_on_hand,
                    "quantity_quarantined": inventory.quantity_quarantined,
                    "version": inventory.version,
                    "written_off": payload.quantity,
                    "category": payload.category.value,
                    "signature_id": signature_id,
                    "movement_id": movement.id,
                    "reason": payload.reason,
                },
                event_type="inventory.written_off",
            )
            return movement
