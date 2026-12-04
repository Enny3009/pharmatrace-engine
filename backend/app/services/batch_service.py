"""
Batch quality actions outside the release signature: quarantine hold, hold release, rejection
and recall. Every change runs through the BATCH state machine and is audited + evented.

Quarantine moves the batch's available stock into ``quantity_quarantined`` on each inventory
row (so it is excluded from FEFO and issuance) and records a QUARANTINE stock movement per row;
lifting the hold reverses it. Recall and rejection block the batch permanently.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFound
from app.core.state_machine import transition
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.services.ledger_service import LedgerService

ZERO = Decimal("0.0000")


class BatchService:
    @staticmethod
    async def get_for_update(db: AsyncSession, org_id: uuid.UUID, batch_id: uuid.UUID) -> Batch:
        batch = (
            await db.execute(
                select(Batch)
                .where(Batch.id == batch_id, Batch.organization_id == org_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if batch is None:
            raise ResourceNotFound("Batch not found.")
        return batch

    @staticmethod
    async def _move_stock(
        db: AsyncSession,
        batch: Batch,
        *,
        to_quarantine: bool,
        actor_id: uuid.UUID | None,
        movement_type: str,
        reason: str,
    ) -> Decimal:
        rows = (
            (
                await db.execute(
                    select(Inventory).where(Inventory.batch_id == batch.id).with_for_update()
                )
            )
            .scalars()
            .all()
        )
        moved = ZERO
        for inv in rows:
            if to_quarantine:
                qty = inv.quantity_on_hand - inv.quantity_reserved - inv.quantity_quarantined
                if qty <= 0:
                    continue
                inv.quantity_quarantined += qty
            else:
                qty = inv.quantity_quarantined
                if qty <= 0:
                    continue
                inv.quantity_quarantined = ZERO
            # quantity_available stays on_hand - reserved (DB constraint); issuance is blocked by the
            # batch status, and FEFO filters on APPROVED/RELEASED batches.
            moved += qty
            if actor_id is not None:
                db.add(
                    StockMovement(
                        organization_id=batch.organization_id,
                        inventory_id=inv.id,
                        product_id=inv.product_id,
                        batch_id=batch.id,
                        storage_location_id=inv.storage_location_id,
                        movement_type=movement_type,
                        quantity=qty,
                        reference_type="BATCH",
                        reference_id=batch.id,
                        reason=reason,
                        performed_by=actor_id,
                    )
                )
        batch.quantity_quarantined = (batch.quantity_quarantined or ZERO) + (
            moved if to_quarantine else -moved
        )
        if batch.quantity_quarantined < 0:
            batch.quantity_quarantined = ZERO
        return moved

    @classmethod
    async def quarantine(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        batch_id: uuid.UUID,
        *,
        actor_id: uuid.UUID | None,
        reason: str,
    ) -> Batch:
        batch = await cls.get_for_update(db, org_id, batch_id)
        previous = transition("BATCH", batch, "QUARANTINED", field="quality_status")
        previous_release = batch.release_status
        batch.release_status = "UNRELEASED"
        batch.status_reason = reason
        moved = await cls._move_stock(
            db,
            batch,
            to_quarantine=True,
            actor_id=actor_id,
            movement_type="QUARANTINE",
            reason=reason,
        )
        await LedgerService.record(
            db,
            organization_id=org_id,
            user_id=actor_id,
            action="BATCH_QUARANTINED",
            entity_type="BATCH",
            entity_id=batch.id,
            old_values={"quality_status": previous, "release_status": previous_release},
            new_values={"quality_status": "QUARANTINED", "reason": reason, "quantity_held": moved},
            event_type="batch.quarantined",
        )
        return batch

    @classmethod
    async def lift_quarantine(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        batch_id: uuid.UUID,
        *,
        actor_id: uuid.UUID,
        reason: str,
    ) -> Batch:
        """Returns a quarantined batch to PENDING. It must still be re-released with an e-signature."""
        batch = await cls.get_for_update(db, org_id, batch_id)
        if batch.quality_status != "QUARANTINED":
            from app.core.exceptions import InvalidStateTransition

            raise InvalidStateTransition(
                "Only a QUARANTINED batch can have its hold lifted.",
                details={"current_status": batch.quality_status},
            )
        transition("BATCH", batch, "PENDING", field="quality_status")
        batch.status_reason = reason
        moved = await cls._move_stock(
            db,
            batch,
            to_quarantine=False,
            actor_id=actor_id,
            movement_type="RELEASE",
            reason=reason,
        )
        await LedgerService.record(
            db,
            organization_id=org_id,
            user_id=actor_id,
            action="BATCH_QUARANTINE_LIFTED",
            entity_type="BATCH",
            entity_id=batch.id,
            old_values={"quality_status": "QUARANTINED"},
            new_values={"quality_status": "PENDING", "reason": reason, "quantity_unheld": moved},
            event_type="batch.quarantine_lifted",
        )
        return batch

    @classmethod
    async def block(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        batch_id: uuid.UUID,
        *,
        actor_id: uuid.UUID | None,
        target: str,
        reason: str,
    ) -> Batch:
        """Terminal states: RECALLED, REJECTED or EXPIRED."""
        batch = await cls.get_for_update(db, org_id, batch_id)
        previous = transition("BATCH", batch, target, field="quality_status")
        batch.release_status = "UNRELEASED"
        batch.status_reason = reason
        held = await cls._move_stock(
            db,
            batch,
            to_quarantine=True,
            actor_id=actor_id,
            movement_type={"RECALLED": "RECALL", "EXPIRED": "EXPIRY"}.get(target, "QUARANTINE"),
            reason=reason,
        )
        await LedgerService.record(
            db,
            organization_id=org_id,
            user_id=actor_id,
            action=f"BATCH_{target}",
            entity_type="BATCH",
            entity_id=batch.id,
            old_values={"quality_status": previous},
            new_values={"quality_status": target, "reason": reason, "quantity_blocked": held},
            event_type=f"batch.{target.lower()}",
        )
        return batch
