"""
Inventory adjustments (cycle-count corrections).

Policy (the ADJUSTMENT_LIMIT rule; 10 units when no rule is on): variances up to the limit are
applied immediately by the requester; larger ones open an approval request and are applied only
when a *different* user with ``inventory.adjust.approve`` approves.

Services flush but never commit; the API layer owns the transaction.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InsufficientInventory, ResourceNotFound, SeparationOfDutiesViolation
from app.core.redis import DistributedLock
from app.core.state_machine import transition
from app.models.inventory import Inventory, StockMovement
from app.models.transfer import InventoryAdjustment
from app.models.user import User
from app.schemas.transfer import InventoryAdjustmentCreate
from app.services.approval_service import ApprovalService
from app.services.ledger_service import LedgerService
from app.services.rule_service import RuleService

ADJUSTMENT_APPROVAL_THRESHOLD = Decimal("10.0000")  # built-in limit


async def adjustment_limit(db: AsyncSession, organization_id: uuid.UUID) -> Decimal:
    """Largest count difference that can be applied without a second person's approval."""
    rule = await RuleService.effective(db, organization_id, "ADJUSTMENT_LIMIT")
    raw = (rule.config if rule else {}).get("max_units_without_approval")
    return ADJUSTMENT_APPROVAL_THRESHOLD if raw is None else Decimal(str(raw))


def _qty(value: Decimal) -> str:
    """7166.0000 -> "7,166"; -4.5000 -> "-4.5"."""
    return f"{value.normalize():,f}"


class AdjustmentService:
    @staticmethod
    async def _get_for_update(
        db: AsyncSession, org_id: uuid.UUID, adj_id: uuid.UUID
    ) -> InventoryAdjustment:
        adj = (
            await db.execute(
                select(InventoryAdjustment)
                .where(
                    InventoryAdjustment.id == adj_id, InventoryAdjustment.organization_id == org_id
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if adj is None:
            raise ResourceNotFound("Adjustment record not found.")
        return adj

    @classmethod
    async def request_adjustment(
        cls,
        db: AsyncSession,
        redis: aioredis.Redis,
        user: User,
        payload: InventoryAdjustmentCreate,
    ) -> InventoryAdjustment:
        org = user.organization_id
        inv = (
            await db.execute(
                select(Inventory).where(
                    Inventory.id == payload.inventory_id, Inventory.organization_id == org
                )
            )
        ).scalar_one_or_none()
        if inv is None:
            raise ResourceNotFound("Inventory record not found.")

        diff = payload.actual_quantity - inv.quantity_on_hand
        needs_approval = abs(diff) > await adjustment_limit(db, org)

        adj = InventoryAdjustment(
            organization_id=org,
            inventory_id=inv.id,
            requested_quantity=inv.quantity_on_hand,
            actual_quantity=payload.actual_quantity,
            difference=diff,
            reason=payload.reason,
            status="PENDING",
            requested_by=user.id,
        )
        db.add(adj)
        await db.flush()

        approval_id = None
        if needs_approval:
            approval = await ApprovalService.open_request(
                db,
                organization_id=org,
                request_type="INVENTORY_ADJUSTMENT",
                reference_id=adj.id,
                requested_by=user.id,
            )
            approval_id = approval.id

        await LedgerService.record(
            db,
            organization_id=org,
            user_id=user.id,
            action="INVENTORY_ADJUSTMENT_REQUESTED",
            entity_type="INVENTORY_ADJUSTMENT",
            entity_id=adj.id,
            old_values=None,
            new_values={
                "inventory_id": inv.id,
                "system_quantity": inv.quantity_on_hand,
                "counted_quantity": payload.actual_quantity,
                "difference": diff,
                "reason": payload.reason,
                "requires_approval": needs_approval,
                "approval_request_id": approval_id,
            },
            event_type="inventory.adjustment_requested",
        )

        if not needs_approval:
            # Below threshold: auto-approved by policy and applied immediately.
            transition("INVENTORY_ADJUSTMENT", adj, "APPROVED")
            adj.approved_at = datetime.now(UTC)
            await cls._execute(db, redis, adj, actor_id=user.id)
        return adj

    @classmethod
    async def approve(
        cls,
        db: AsyncSession,
        redis: aioredis.Redis,
        user: User,
        adjustment_id: uuid.UUID,
        *,
        comments: str | None = None,
    ) -> InventoryAdjustment:
        adj = await cls._get_for_update(db, user.organization_id, adjustment_id)
        if adj.requested_by == user.id:
            raise SeparationOfDutiesViolation(
                "Separation of Duties violation: the requester cannot approve their own adjustment."
            )
        transition("INVENTORY_ADJUSTMENT", adj, "APPROVED")
        adj.approved_by = user.id
        adj.approved_at = datetime.now(UTC)
        await ApprovalService.close_pending_for(
            db,
            organization_id=user.organization_id,
            reference_id=adj.id,
            decided_by=user.id,
            approved=True,
            comments=comments,
        )
        await cls._execute(db, redis, adj, actor_id=user.id)
        return adj

    @classmethod
    async def reject(
        cls, db: AsyncSession, user: User, adjustment_id: uuid.UUID, *, comments: str
    ) -> InventoryAdjustment:
        adj = await cls._get_for_update(db, user.organization_id, adjustment_id)
        if adj.requested_by == user.id:
            raise SeparationOfDutiesViolation(
                "Separation of Duties violation: the requester cannot decide their own adjustment."
            )
        previous = transition("INVENTORY_ADJUSTMENT", adj, "REJECTED")
        adj.approved_by = user.id
        await ApprovalService.close_pending_for(
            db,
            organization_id=user.organization_id,
            reference_id=adj.id,
            decided_by=user.id,
            approved=False,
            comments=comments,
        )
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="INVENTORY_ADJUSTMENT_REJECTED",
            entity_type="INVENTORY_ADJUSTMENT",
            entity_id=adj.id,
            old_values={"status": previous},
            new_values={"status": adj.status, "comments": comments},
            event_type="inventory.adjustment_rejected",
        )
        return adj

    @staticmethod
    async def _execute(
        db: AsyncSession, redis: aioredis.Redis, adj: InventoryAdjustment, *, actor_id: uuid.UUID
    ) -> None:
        async with DistributedLock(redis, f"inventory:{adj.inventory_id}"):
            inv = (
                await db.execute(
                    select(Inventory).where(Inventory.id == adj.inventory_id).with_for_update()
                )
            ).scalar_one()

            old_values = {
                "quantity_on_hand": inv.quantity_on_hand,
                "quantity_available": inv.quantity_available,
                "version": inv.version,
            }
            # Apply the counted *delta* to the current balance, so stock issued between the
            # request and the approval is not silently overwritten.
            delta = adj.actual_quantity - adj.requested_quantity
            current = inv.quantity_on_hand
            if current + delta < 0 or current + delta - inv.quantity_reserved < 0:
                raise InsufficientInventory(
                    f"This count is out of date. It was recorded when the system showed "
                    f"{_qty(adj.requested_quantity)} units; stock has changed since and is now "
                    f"{_qty(current)}, so applying its difference of {_qty(delta)} would leave less "
                    "than zero. Reject it and record a new count.",
                    code="STALE_COUNT",
                    details={
                        "counted_against": str(adj.requested_quantity),
                        "on_hand_now": str(current),
                        "difference": str(delta),
                        "reserved": str(inv.quantity_reserved),
                    },
                )
            inv.quantity_on_hand = current + delta
            inv.quantity_available = inv.quantity_on_hand - inv.quantity_reserved

            move = StockMovement(
                organization_id=adj.organization_id,
                inventory_id=inv.id,
                product_id=inv.product_id,
                batch_id=inv.batch_id,
                storage_location_id=inv.storage_location_id,
                movement_type="ADJUSTMENT",
                quantity=delta,
                reference_type="INVENTORY_ADJUSTMENT",
                reference_id=adj.id,
                reason=adj.reason,
                performed_by=actor_id,
            )
            db.add(move)
            transition("INVENTORY_ADJUSTMENT", adj, "COMPLETED")
            await db.flush()

            await LedgerService.record(
                db,
                organization_id=adj.organization_id,
                user_id=actor_id,
                action="INVENTORY_ADJUSTMENT_EXECUTED",
                entity_type="INVENTORY",
                entity_id=inv.id,
                old_values=old_values,
                new_values={
                    "quantity_on_hand": inv.quantity_on_hand,
                    "quantity_available": inv.quantity_available,
                    "version": inv.version,
                    "difference": delta,
                    "adjustment_id": adj.id,
                    "movement_id": move.id,
                },
                event_type="inventory.adjusted",
            )
