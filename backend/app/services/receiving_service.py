"""
Goods receiving & receiving inspection.

    receive (PENDING) --inspect--> INSPECTED --accept--> ACCEPTED | PARTIALLY_ACCEPTED
                                            \\--reject--> REJECTED

Acceptance materializes stock: one batch per product (or tops up an existing batch for a split
delivery of the same lot), inventory per storage location, a RECEIPT stock movement, PO
received quantities and PO status. Accepted batches stay PENDING/UNRELEASED until QA signs a
21 CFR Part 11 release, so received stock can never be issued un-released.

Separation of Duties: the operator who physically received goods cannot inspect or accept them.
Services flush but never commit; the API layer owns the transaction.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    ComplianceViolation,
    DomainError,
    DuplicateRequest,
    InvalidStateTransition,
    ResourceNotFound,
    SeparationOfDutiesViolation,
)
from app.core.state_machine import assert_transition, transition
from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.purchase_order import PurchaseOrder
from app.models.receipt import GoodsReceipt, GoodsReceiptItem, Inspection
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.receipt import BatchDetails, GoodsReceiptItemCreate, GoodsReceiptItemQuantity
from app.services.ledger_service import LedgerService

ZERO = Decimal("0.0000")


def _now() -> datetime:
    return datetime.now(UTC)


class ReceivingService:
    # ------------------------------------------------------------------ loading
    @staticmethod
    async def get_receipt(
        db: AsyncSession, org_id: uuid.UUID, receipt_id: uuid.UUID, *, lock: bool = False
    ) -> GoodsReceipt:
        stmt = (
            select(GoodsReceipt)
            .where(GoodsReceipt.id == receipt_id, GoodsReceipt.organization_id == org_id)
            .options(
                selectinload(GoodsReceipt.items),
                selectinload(GoodsReceipt.inspections),
                selectinload(GoodsReceipt.purchase_order).selectinload(PurchaseOrder.items),
            )
            .execution_options(populate_existing=True)
        )
        if lock:
            stmt = stmt.with_for_update(of=GoodsReceipt)
        receipt = (await db.execute(stmt)).scalar_one_or_none()
        if receipt is None:
            raise ResourceNotFound("Goods receipt not found.")
        return receipt

    @staticmethod
    def _assert_not_receiver(receipt: GoodsReceipt, user: User, action: str) -> None:
        if receipt.received_by == user.id:
            raise SeparationOfDutiesViolation(
                f"Separation of Duties: the operator who received the goods cannot {action} them."
            )

    # ------------------------------------------------------------------ receive
    @classmethod
    async def create_receipt(
        cls,
        db: AsyncSession,
        user: User,
        *,
        purchase_order_id: uuid.UUID,
        warehouse_id: uuid.UUID,
        receipt_number: str,
        notes: str | None,
        items: list[GoodsReceiptItemCreate],
    ) -> GoodsReceipt:
        org = user.organization_id
        number = receipt_number.strip().upper()
        clash = (
            await db.execute(
                select(GoodsReceipt.id).where(
                    GoodsReceipt.organization_id == org, GoodsReceipt.receipt_number == number
                )
            )
        ).scalar_one_or_none()
        if clash is not None:
            raise DuplicateRequest(
                f"Receipt number '{number}' already exists.", code="RECEIPT_NUMBER_TAKEN"
            )

        po = (
            await db.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.id == purchase_order_id, PurchaseOrder.organization_id == org)
                .options(selectinload(PurchaseOrder.items))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if po is None:
            raise ResourceNotFound("Purchase order not found.")
        if po.status not in ("APPROVED", "PARTIALLY_RECEIVED"):
            raise InvalidStateTransition(
                f"Cannot receive goods for a PO in '{po.status}' state.",
                details={
                    "current_status": po.status,
                    "allowed": ["APPROVED", "PARTIALLY_RECEIVED"],
                },
            )

        warehouse = (
            await db.execute(
                select(Warehouse).where(
                    Warehouse.id == warehouse_id, Warehouse.organization_id == org
                )
            )
        ).scalar_one_or_none()
        if warehouse is None:
            raise ResourceNotFound("Warehouse not found.")
        if warehouse.status != "ACTIVE":
            raise DomainError(
                "Warehouse is not active.", code="WAREHOUSE_INACTIVE", status_code=409
            )

        po_lines = {i.product_id: i for i in po.items}
        receipt_items: list[GoodsReceiptItem] = []
        for item in items:
            line = po_lines.get(item.product_id)
            if line is None:
                raise DomainError(
                    f"Product '{item.product_id}' is not on this purchase order.",
                    code="PRODUCT_NOT_ON_PO",
                )
            location = (
                await db.execute(
                    select(StorageLocation).where(
                        StorageLocation.id == item.storage_location_id,
                        StorageLocation.warehouse_id == warehouse.id,
                    )
                )
            ).scalar_one_or_none()
            if location is None:
                raise ResourceNotFound(
                    f"Storage location '{item.storage_location_id}' not found in warehouse."
                )
            if location.status != "ACTIVE":
                raise DomainError(
                    "Storage location is not active.", code="LOCATION_INACTIVE", status_code=409
                )
            receipt_items.append(
                GoodsReceiptItem(
                    product_id=item.product_id,
                    storage_location_id=item.storage_location_id,
                    quantity_received=item.quantity_received,
                    quantity_accepted=ZERO,
                    quantity_rejected=ZERO,
                )
            )

        # Over-delivery guard: received so far + this delivery may not exceed what was ordered.
        incoming: dict[uuid.UUID, Decimal] = {}
        for it in receipt_items:
            incoming[it.product_id] = incoming.get(it.product_id, ZERO) + it.quantity_received
        over = {
            str(pid): str(qty)
            for pid, qty in incoming.items()
            if po_lines[pid].received_quantity + qty > po_lines[pid].ordered_quantity
        }
        if over:
            raise ComplianceViolation(
                "Delivery exceeds the ordered quantity on the purchase order.",
                code="OVER_DELIVERY",
                details={"products": over},
            )

        receipt = GoodsReceipt(
            organization_id=org,
            purchase_order_id=po.id,
            warehouse_id=warehouse.id,
            receipt_number=number,
            received_by=user.id,
            received_at=_now(),
            notes=notes,
            status="PENDING",
            items=receipt_items,
        )
        db.add(receipt)
        await db.flush()

        await LedgerService.record(
            db,
            organization_id=org,
            user_id=user.id,
            action="GOODS_RECEIVED",
            entity_type="GOODS_RECEIPT",
            entity_id=receipt.id,
            old_values=None,
            new_values={
                "receipt_number": number,
                "purchase_order_id": po.id,
                "warehouse_id": warehouse.id,
                "status": "PENDING",
                "items": [
                    {
                        "product_id": it.product_id,
                        "quantity_received": it.quantity_received,
                        "storage_location_id": it.storage_location_id,
                    }
                    for it in receipt_items
                ],
            },
            event_type="purchase_order.goods_received",
        )
        return receipt

    @classmethod
    async def update_receipt(
        cls,
        db: AsyncSession,
        user: User,
        receipt_id: uuid.UUID,
        *,
        notes: str | None,
        item_quantities: list[GoodsReceiptItemQuantity] | None,
        notes_set: bool,
    ) -> GoodsReceipt:
        receipt = await cls.get_receipt(db, user.organization_id, receipt_id, lock=True)
        if receipt.status != "PENDING":
            raise InvalidStateTransition(
                "Receipts can only be corrected before inspection.", code="RECEIPT_NOT_EDITABLE"
            )
        old: dict[str, object] = {}
        new: dict[str, object] = {}
        if notes_set:
            old["notes"], new["notes"] = receipt.notes, notes
            receipt.notes = notes
        for correction in item_quantities or []:
            line = next((i for i in receipt.items if i.id == correction.item_id), None)
            if line is None:
                raise ResourceNotFound(f"Receipt line '{correction.item_id}' not found.")
            if correction.quantity <= 0:
                raise DomainError("Received quantity must be positive.", code="INVALID_QUANTITY")
            old[f"line:{line.id}"] = line.quantity_received
            new[f"line:{line.id}"] = correction.quantity
            line.quantity_received = correction.quantity
        if new:
            await LedgerService.record(
                db,
                organization_id=user.organization_id,
                user_id=user.id,
                action="GOODS_RECEIPT_CORRECTED",
                entity_type="GOODS_RECEIPT",
                entity_id=receipt.id,
                old_values=old,
                new_values=new,
            )
        return receipt

    # ------------------------------------------------------------------ inspect
    @classmethod
    async def open_inspection(
        cls,
        db: AsyncSession,
        user: User,
        receipt_id: uuid.UUID,
        *,
        inspection_type: str,
        notes: str | None,
    ) -> Inspection:
        receipt = await cls.get_receipt(db, user.organization_id, receipt_id, lock=True)
        cls._assert_not_receiver(receipt, user, "inspect")
        if receipt.status not in ("PENDING", "INSPECTED"):
            raise InvalidStateTransition(
                f"Receipt in status {receipt.status} cannot be inspected.",
                details={"current_status": receipt.status},
            )
        inspection = Inspection(
            organization_id=user.organization_id,
            goods_receipt_id=receipt.id,
            inspector_id=user.id,
            result="PENDING",
            inspection_type=inspection_type.upper(),
            notes=notes,
        )
        db.add(inspection)
        await db.flush()
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="INSPECTION_OPENED",
            entity_type="INSPECTION",
            entity_id=inspection.id,
            old_values=None,
            new_values={
                "goods_receipt_id": receipt.id,
                "inspection_type": inspection.inspection_type,
            },
        )
        return inspection

    @classmethod
    async def record_result(
        cls,
        db: AsyncSession,
        user: User,
        receipt_id: uuid.UUID,
        *,
        result: str,
        notes: str | None,
        inspection: Inspection | None = None,
    ) -> Inspection:
        """Records a PASSED / FAILED / CONDITIONAL result. FAILED rejects the receipt."""
        receipt = await cls.get_receipt(db, user.organization_id, receipt_id, lock=True)
        cls._assert_not_receiver(receipt, user, "inspect")
        target = "REJECTED" if result == "FAILED" else "INSPECTED"
        if not (receipt.status == "INSPECTED" and target == "INSPECTED"):
            assert_transition("GOODS_RECEIPT", receipt.status, target)

        if inspection is None:
            inspection = Inspection(
                organization_id=user.organization_id,
                goods_receipt_id=receipt.id,
                inspector_id=user.id,
                inspection_type="RECEIVING",
            )
            db.add(inspection)
        elif inspection.result != "PENDING":
            raise InvalidStateTransition(
                f"Inspection already concluded as {inspection.result}.", code="INSPECTION_CLOSED"
            )
        inspection.result = result
        inspection.inspector_id = user.id
        inspection.inspected_at = _now()
        if notes:
            inspection.notes = notes

        previous = receipt.status
        if target == "REJECTED":
            await cls._reject(db, user, receipt, reason=notes or "Inspection failed")
        else:
            receipt.status = "INSPECTED"
        await db.flush()

        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="GOODS_RECEIPT_INSPECTED",
            entity_type="GOODS_RECEIPT",
            entity_id=receipt.id,
            old_values={"status": previous},
            new_values={
                "status": receipt.status,
                "inspection_id": inspection.id,
                "result": result,
                "notes": notes,
            },
            event_type="goods_receipt.inspected",
        )
        return inspection

    # ------------------------------------------------------------------ accept / reject
    @classmethod
    async def accept(
        cls,
        db: AsyncSession,
        user: User,
        receipt_id: uuid.UUID,
        details: BatchDetails,
        accepted_quantities: list[GoodsReceiptItemQuantity] | None = None,
    ) -> GoodsReceipt:
        receipt = await cls.get_receipt(db, user.organization_id, receipt_id, lock=True)
        cls._assert_not_receiver(receipt, user, "accept")
        passed = [i for i in receipt.inspections if i.result in ("PASSED", "CONDITIONAL")]
        if receipt.status != "INSPECTED" or not passed:
            raise InvalidStateTransition(
                "A receipt can only be accepted after a PASSED or CONDITIONAL inspection.",
                code="INSPECTION_REQUIRED",
                details={"current_status": receipt.status},
            )
        if details.expiry_date <= date.today():
            raise ComplianceViolation(
                "Cannot accept already-expired material.", code="EXPIRED_ON_RECEIPT"
            )

        overrides = {q.item_id: q.quantity for q in accepted_quantities or []}
        unknown = set(overrides) - {i.id for i in receipt.items}
        if unknown:
            raise ResourceNotFound(
                "Unknown receipt line(s).", details={"item_ids": sorted(map(str, unknown))}
            )

        po = receipt.purchase_order
        org = user.organization_id
        batches: dict[uuid.UUID, Batch] = {}
        created: list[dict[str, object]] = []

        for line in receipt.items:
            accepted = overrides.get(line.id, line.quantity_received)
            if accepted < 0 or accepted > line.quantity_received:
                raise DomainError(
                    "Accepted quantity must be between 0 and the received quantity.",
                    code="INVALID_QUANTITY",
                    details={"item_id": str(line.id), "received": str(line.quantity_received)},
                )
            line.quantity_accepted = accepted
            line.quantity_rejected = line.quantity_received - accepted
            if accepted == 0:
                continue

            batch = batches.get(line.product_id) or await cls._batch_for(
                db, org, line.product_id, po.supplier_id, details, user
            )
            batches[line.product_id] = batch
            batch.quantity_received += accepted
            batch.quantity_available += accepted
            line.batch_id = batch.id

            inventory = (
                await db.execute(
                    select(Inventory)
                    .where(
                        Inventory.product_id == line.product_id,
                        Inventory.batch_id == batch.id,
                        Inventory.storage_location_id == line.storage_location_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if inventory is None:
                inventory = Inventory(
                    organization_id=org,
                    product_id=line.product_id,
                    batch_id=batch.id,
                    storage_location_id=line.storage_location_id,
                    quantity_on_hand=ZERO,
                    quantity_reserved=ZERO,
                    quantity_available=ZERO,
                    quantity_damaged=ZERO,
                    quantity_quarantined=ZERO,
                )
                db.add(inventory)
                await db.flush()
            inventory.quantity_on_hand += accepted
            inventory.quantity_available = inventory.quantity_on_hand - inventory.quantity_reserved

            db.add(
                StockMovement(
                    organization_id=org,
                    inventory_id=inventory.id,
                    product_id=line.product_id,
                    batch_id=batch.id,
                    storage_location_id=line.storage_location_id,
                    movement_type="RECEIPT",
                    quantity=accepted,
                    reference_type="GOODS_RECEIPT",
                    reference_id=receipt.id,
                    reason=f"Goods receipt {receipt.receipt_number} accepted after inspection",
                    performed_by=user.id,
                )
            )
            for po_line in po.items:
                if po_line.product_id == line.product_id:
                    po_line.received_quantity += accepted
            created.append(
                {
                    "batch_id": batch.id,
                    "batch_number": batch.batch_number,
                    "product_id": line.product_id,
                    "inventory_id": inventory.id,
                    "quantity": accepted,
                }
            )

        total_accepted = sum((i.quantity_accepted for i in receipt.items), ZERO)
        if total_accepted == 0:
            raise DomainError(
                "Nothing accepted; use the reject endpoint instead.",
                code="NOTHING_ACCEPTED",
                status_code=409,
            )
        fully = all(i.quantity_rejected == 0 for i in receipt.items)
        previous = transition(
            "GOODS_RECEIPT", receipt, "ACCEPTED" if fully else "PARTIALLY_ACCEPTED"
        )
        for insp in passed:
            if insp.batch_id is None and batches:
                insp.batch_id = next(iter(batches.values())).id

        all_received = all(i.received_quantity >= i.ordered_quantity for i in po.items)
        po_previous = po.status
        transition("PURCHASE_ORDER", po, "RECEIVED" if all_received else "PARTIALLY_RECEIVED")
        await db.flush()

        await LedgerService.record(
            db,
            organization_id=org,
            user_id=user.id,
            action="GOODS_RECEIPT_ACCEPTED",
            entity_type="GOODS_RECEIPT",
            entity_id=receipt.id,
            old_values={"status": previous, "purchase_order_status": po_previous},
            new_values={
                "status": receipt.status,
                "purchase_order_status": po.status,
                "batches": created,
                "rejected": {
                    str(i.id): i.quantity_rejected for i in receipt.items if i.quantity_rejected > 0
                },
            },
            event_type="goods_receipt.accepted",
        )
        return receipt

    @staticmethod
    async def _batch_for(
        db: AsyncSession,
        org: uuid.UUID,
        product_id: uuid.UUID,
        supplier_id: uuid.UUID,
        details: BatchDetails,
        user: User,
    ) -> Batch:
        number = details.batch_number.strip().upper()
        lot = details.lot_number.strip().upper()
        existing = (
            await db.execute(
                select(Batch)
                .where(
                    Batch.organization_id == org,
                    Batch.product_id == product_id,
                    Batch.batch_number == number,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if existing is not None:
            # Split delivery of the same lot is legitimate only if the master data matches exactly.
            if existing.lot_number != lot or existing.expiry_date != details.expiry_date:
                raise DuplicateRequest(
                    f"Batch '{number}' already exists for this product with different lot/expiry data.",
                    code="BATCH_MASTER_MISMATCH",
                )
            if existing.quality_status in ("REJECTED", "RECALLED", "EXPIRED"):
                raise ComplianceViolation(
                    f"Batch '{number}' is {existing.quality_status}; further receipts are blocked.",
                    code="BATCH_BLOCKED",
                )
            return existing

        batch = Batch(
            organization_id=org,
            product_id=product_id,
            supplier_id=supplier_id,
            batch_number=number,
            lot_number=lot,
            manufacturing_date=details.manufacturing_date,
            expiry_date=details.expiry_date,
            quantity_received=ZERO,
            quantity_available=ZERO,
            quality_status="PENDING",
            release_status="UNRELEASED",
            unit_cost=details.unit_cost,
            created_by=user.id,
        )
        db.add(batch)
        await db.flush()
        await LedgerService.record(
            db,
            organization_id=org,
            user_id=user.id,
            action="BATCH_CREATED",
            entity_type="BATCH",
            entity_id=batch.id,
            old_values=None,
            new_values={
                "batch_number": number,
                "lot_number": lot,
                "product_id": product_id,
                "expiry_date": details.expiry_date,
                "quality_status": "PENDING",
                "release_status": "UNRELEASED",
            },
            event_type="batch.created",
        )
        return batch

    @classmethod
    async def reject(
        cls, db: AsyncSession, user: User, receipt_id: uuid.UUID, *, reason: str
    ) -> GoodsReceipt:
        receipt = await cls.get_receipt(db, user.organization_id, receipt_id, lock=True)
        cls._assert_not_receiver(receipt, user, "reject")
        await cls._reject(db, user, receipt, reason=reason)
        return receipt

    @staticmethod
    async def _reject(db: AsyncSession, user: User, receipt: GoodsReceipt, *, reason: str) -> None:
        previous = transition("GOODS_RECEIPT", receipt, "REJECTED")
        for line in receipt.items:
            line.quantity_accepted = ZERO
            line.quantity_rejected = line.quantity_received
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="GOODS_RECEIPT_REJECTED",
            entity_type="GOODS_RECEIPT",
            entity_id=receipt.id,
            old_values={"status": previous},
            new_values={"status": "REJECTED", "reason": reason},
            event_type="goods_receipt.rejected",
        )
