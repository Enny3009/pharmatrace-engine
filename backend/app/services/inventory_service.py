import uuid
from datetime import date
from decimal import Decimal

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BatchNotAvailable,
    ConcurrencyConflict,
    ExpiredBatch,
    InsufficientInventory,
    QuarantinedBatch,
    ResourceNotFound,
)
from app.core.redis import DistributedLock
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.warehouse import StorageLocation
from app.schemas.inventory import FEFOAllocationItem, FEFOResponse, StockIssueRequest
from app.services.ledger_service import LedgerService


def assert_batch_issuable(batch: Batch, *, operation: str = "issued") -> None:
    """
    cGMP business rules 2-4: expired, quarantined, recalled, rejected or unreleased
    batches can never leave controlled stock through normal operations.
    """
    if batch.quality_status == "QUARANTINED":
        raise QuarantinedBatch(
            f"Batch '{batch.batch_number}' is quarantined and cannot be {operation}.",
            details={"batch_id": str(batch.id)},
        )
    if batch.quality_status in ("RECALLED", "REJECTED", "EXPIRED"):
        raise BatchNotAvailable(
            f"Batch '{batch.batch_number}' is {batch.quality_status} and cannot be {operation}.",
            code=f"BATCH_{batch.quality_status}",
            details={"batch_id": str(batch.id)},
        )
    if batch.expiry_date <= date.today():
        raise ExpiredBatch(
            f"Batch '{batch.batch_number}' expired on {batch.expiry_date.isoformat()}.",
            details={"batch_id": str(batch.id), "expiry_date": batch.expiry_date.isoformat()},
        )
    if batch.quality_status != "APPROVED" or batch.release_status != "RELEASED":
        raise BatchNotAvailable(
            f"Batch '{batch.batch_number}' has not been QA-released "
            f"(quality={batch.quality_status}, release={batch.release_status}).",
            code="BATCH_NOT_RELEASED",
            details={"batch_id": str(batch.id)},
        )


class InventoryService:
    """Core cGMP inventory engine managing concurrency locks and FEFO queries."""

    @staticmethod
    async def get_fefo_recommendation(
        db: AsyncSession,
        organization_id: uuid.UUID,
        product_id: uuid.UUID,
        requested_quantity: Decimal,
    ) -> FEFOResponse:
        """
        FEFO Resolution Algorithm:
        Resolves available inventory lots for a product ordered strictly by:
        1. Nearest Expiration Date (expiry_date ASC)
        2. Highest Stock Depth (quantity_available DESC)
        Excludes quarantined, rejected, recalled, unreleased and expired lots.
        """
        today = date.today()

        stmt = (
            select(Inventory, Batch, StorageLocation)
            .join(Batch, Batch.id == Inventory.batch_id)
            .join(StorageLocation, StorageLocation.id == Inventory.storage_location_id)
            .where(
                Inventory.organization_id == organization_id,
                Inventory.product_id == product_id,
                Inventory.quantity_available > 0,
                Batch.quality_status == "APPROVED",
                Batch.release_status == "RELEASED",
                Batch.expiry_date > today,
            )
            .order_by(Batch.expiry_date.asc(), Inventory.quantity_available.desc())
        )

        rows = (await db.execute(stmt)).all()

        allocations: list[FEFOAllocationItem] = []
        remaining_needed = requested_quantity

        for inv, batch, loc in rows:
            if remaining_needed <= 0:
                break

            alloc_qty = min(inv.quantity_available, remaining_needed)
            allocations.append(
                FEFOAllocationItem(
                    inventory_id=inv.id,
                    batch_id=batch.id,
                    batch_number=batch.batch_number,
                    lot_number=batch.lot_number,
                    expiry_date=batch.expiry_date,
                    storage_location_id=loc.id,
                    storage_location_code=loc.code,
                    quantity_available=inv.quantity_available,
                    allocated_quantity=alloc_qty,
                )
            )
            remaining_needed -= alloc_qty

        return FEFOResponse(
            product_id=product_id,
            requested_quantity=requested_quantity,
            total_allocated=requested_quantity - remaining_needed,
            fully_allocated=(remaining_needed <= 0),
            allocations=allocations,
        )

    @staticmethod
    async def issue_stock_guarded(
        db: AsyncSession,
        redis: aioredis.Redis,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: StockIssueRequest,
    ) -> StockMovement:
        """
        Three-layer concurrency-safe stock issuance, committed as ONE ACID transaction:

        - Layer 1: Redis distributed lock (SET lock:inventory:{id} NX EX 10, owner-token release)
        - Layer 2: PostgreSQL row lock (SELECT ... FOR UPDATE)
        - Layer 3: Optimistic version check (client `expected_version` + ORM version_id_col)

        Inside the transaction: balance mutation + stock_movements row + hash-chained
        audit_ledger row + outbox_events row. All or nothing.
        """
        async with DistributedLock(redis, f"inventory:{payload.inventory_id}", ttl_seconds=10):
            inventory = (
                await db.execute(
                    select(Inventory)
                    .where(
                        Inventory.id == payload.inventory_id,
                        Inventory.organization_id == organization_id,
                    )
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

            batch = (
                await db.execute(
                    select(Batch).where(Batch.id == inventory.batch_id).with_for_update()
                )
            ).scalar_one()
            assert_batch_issuable(batch)

            if inventory.quantity_available < payload.quantity:
                raise InsufficientInventory(
                    "Insufficient available stock.",
                    details={
                        "requested": str(payload.quantity),
                        "available": str(inventory.quantity_available),
                    },
                )

            old_values = {
                "quantity_on_hand": inventory.quantity_on_hand,
                "quantity_available": inventory.quantity_available,
                "version": inventory.version,
            }

            inventory.quantity_on_hand -= payload.quantity
            inventory.quantity_available = inventory.quantity_on_hand - inventory.quantity_reserved
            batch.quantity_available -= payload.quantity

            movement = StockMovement(
                organization_id=organization_id,
                inventory_id=inventory.id,
                product_id=inventory.product_id,
                batch_id=inventory.batch_id,
                storage_location_id=inventory.storage_location_id,
                movement_type="ISSUE",
                quantity=payload.quantity,
                reference_type=payload.reference_type,
                reference_id=payload.reference_id,
                reason=payload.reason,
                performed_by=user_id,
            )
            db.add(movement)
            await db.flush()  # executes the versioned UPDATE; StaleDataError -> 409

            await LedgerService.record(
                db,
                organization_id=organization_id,
                user_id=user_id,
                action="STOCK_ISSUED",
                entity_type="INVENTORY",
                entity_id=inventory.id,
                old_values=old_values,
                new_values={
                    "quantity_on_hand": inventory.quantity_on_hand,
                    "quantity_available": inventory.quantity_available,
                    "version": inventory.version,
                    "movement_id": movement.id,
                    "quantity_issued": payload.quantity,
                    "reason": payload.reason,
                },
                event_type="inventory.issued",
                event_payload={
                    "inventory_id": inventory.id,
                    "product_id": inventory.product_id,
                    "batch_id": inventory.batch_id,
                    "batch_number": batch.batch_number,
                    "quantity": payload.quantity,
                    "quantity_available": inventory.quantity_available,
                    "movement_id": movement.id,
                },
            )

            await db.commit()
            await db.refresh(movement)
            return movement
