"""Purchase order lifecycle: DRAFT -> PENDING_APPROVAL -> APPROVED -> (PARTIALLY_)RECEIVED."""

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
from app.core.state_machine import transition
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.purchase_order import POCreate, POItemCreate
from app.services.approval_service import ApprovalService
from app.services.ledger_service import LedgerService


class PurchaseOrderService:
    @staticmethod
    async def get_for_update(
        db: AsyncSession, org_id: uuid.UUID, po_id: uuid.UUID
    ) -> PurchaseOrder:
        po = (
            await db.execute(
                select(PurchaseOrder)
                .where(PurchaseOrder.id == po_id, PurchaseOrder.organization_id == org_id)
                .options(selectinload(PurchaseOrder.items))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if po is None:
            raise ResourceNotFound("Purchase order not found.")
        return po

    @staticmethod
    async def create(db: AsyncSession, user: User, payload: POCreate) -> PurchaseOrder:
        org = user.organization_id
        po_number = payload.po_number.strip().upper()
        exists = (
            await db.execute(
                select(PurchaseOrder.id).where(
                    PurchaseOrder.organization_id == org, PurchaseOrder.po_number == po_number
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise DuplicateRequest(
                f"Purchase order '{po_number}' already exists.", code="PO_NUMBER_TAKEN"
            )

        supplier = (
            await db.execute(
                select(Supplier).where(
                    Supplier.id == payload.supplier_id, Supplier.organization_id == org
                )
            )
        ).scalar_one_or_none()
        if supplier is None:
            raise ResourceNotFound("Supplier not found.")
        # SUPPLIER_VERIFICATION: required by GMP, so always enforced whatever the rule says.
        if supplier.compliance_status != "APPROVED" or supplier.status != "ACTIVE":
            raise ComplianceViolation(
                "Purchase orders can only be raised against approved, active suppliers.",
                code="UNAPPROVED_SUPPLIER",
                details={
                    "compliance_status": supplier.compliance_status,
                    "status": supplier.status,
                },
            )

        total = Decimal("0.00")
        items: list[PurchaseOrderItem] = []
        for item in payload.items:
            product = (
                await db.execute(
                    select(Product).where(
                        Product.id == item.product_id, Product.organization_id == org
                    )
                )
            ).scalar_one_or_none()
            if product is None:
                raise ResourceNotFound(f"Product '{item.product_id}' not found.")
            total += (item.ordered_quantity * item.unit_cost).quantize(Decimal("0.01"))
            items.append(
                PurchaseOrderItem(
                    product_id=product.id,
                    ordered_quantity=item.ordered_quantity,
                    unit_cost=item.unit_cost,
                )
            )

        po = PurchaseOrder(
            organization_id=org,
            supplier_id=supplier.id,
            po_number=po_number,
            status="DRAFT",
            subtotal=total,
            tax=payload.tax,
            total=total + payload.tax,
            currency=payload.currency.upper(),
            order_date=payload.order_date or date.today(),
            expected_delivery_date=payload.expected_delivery_date,
            notes=payload.notes,
            created_by=user.id,
            items=items,
        )
        db.add(po)
        await db.flush()

        await LedgerService.record(
            db,
            organization_id=org,
            user_id=user.id,
            action="PURCHASE_ORDER_CREATED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values=None,
            new_values={
                "po_number": po_number,
                "supplier_id": supplier.id,
                "status": "DRAFT",
                "total": total,
                "items": [
                    {
                        "product_id": i.product_id,
                        "ordered_quantity": i.ordered_quantity,
                        "unit_cost": i.unit_cost,
                    }
                    for i in items
                ],
            },
            event_type="purchase_order.created",
        )
        return po

    # ------------------------------------------------------------ draft editing
    @staticmethod
    def _require_draft(po: PurchaseOrder) -> None:
        if po.status != "DRAFT":
            raise InvalidStateTransition(
                "Only DRAFT purchase orders can be edited.",
                code="PO_NOT_EDITABLE",
                details={"current_status": po.status},
            )

    @staticmethod
    def _recalculate(po: PurchaseOrder) -> None:
        po.subtotal = sum(
            ((i.ordered_quantity * i.unit_cost).quantize(Decimal("0.01")) for i in po.items),
            Decimal("0.00"),
        )
        po.total = po.subtotal + (po.tax or Decimal("0.00"))

    @classmethod
    async def update_header(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, changes: dict
    ) -> PurchaseOrder:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        cls._require_draft(po)
        if "supplier_id" in changes and changes["supplier_id"] is not None:
            supplier = (
                await db.execute(
                    select(Supplier).where(
                        Supplier.id == changes["supplier_id"],
                        Supplier.organization_id == user.organization_id,
                    )
                )
            ).scalar_one_or_none()
            if supplier is None:
                raise ResourceNotFound("Supplier not found.")
            if supplier.compliance_status != "APPROVED" or supplier.status != "ACTIVE":
                raise ComplianceViolation(
                    "Purchase orders can only be raised against approved, active suppliers.",
                    code="UNAPPROVED_SUPPLIER",
                )
        if "currency" in changes and changes["currency"]:
            changes["currency"] = changes["currency"].upper()
        old = {k: getattr(po, k) for k in changes}
        for key, value in changes.items():
            setattr(po, key, value)
        cls._recalculate(po)
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_UPDATED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values=old,
            new_values={**changes, "total": po.total},
        )
        return po

    @classmethod
    async def add_item(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, item: "POItemCreate"
    ) -> PurchaseOrderItem:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        cls._require_draft(po)
        product = (
            await db.execute(
                select(Product).where(
                    Product.id == item.product_id, Product.organization_id == user.organization_id
                )
            )
        ).scalar_one_or_none()
        if product is None:
            raise ResourceNotFound(f"Product '{item.product_id}' not found.")
        if any(i.product_id == item.product_id for i in po.items):
            raise DuplicateRequest(
                "This product is already on the purchase order; update that line instead.",
                code="PO_LINE_EXISTS",
            )
        line = PurchaseOrderItem(
            product_id=product.id, ordered_quantity=item.ordered_quantity, unit_cost=item.unit_cost
        )
        po.items.append(line)
        cls._recalculate(po)
        await db.flush()
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_LINE_ADDED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values=None,
            new_values={
                "item_id": line.id,
                "product_id": product.id,
                "ordered_quantity": item.ordered_quantity,
                "unit_cost": item.unit_cost,
                "total": po.total,
            },
        )
        return line

    @classmethod
    async def update_item(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, item_id: uuid.UUID, changes: dict
    ) -> PurchaseOrderItem:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        cls._require_draft(po)
        line = next((i for i in po.items if i.id == item_id), None)
        if line is None:
            raise ResourceNotFound("Purchase order line not found.")
        old = {k: getattr(line, k) for k in changes}
        for key, value in changes.items():
            setattr(line, key, value)
        cls._recalculate(po)
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_LINE_UPDATED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values={"item_id": item_id, **old},
            new_values={"item_id": item_id, **changes, "total": po.total},
        )
        return line

    @classmethod
    async def remove_item(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, item_id: uuid.UUID
    ) -> None:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        cls._require_draft(po)
        line = next((i for i in po.items if i.id == item_id), None)
        if line is None:
            raise ResourceNotFound("Purchase order line not found.")
        if len(po.items) == 1:
            raise DomainError(
                "A purchase order must keep at least one line.",
                code="PO_LAST_LINE",
                status_code=409,
            )
        po.items.remove(line)
        cls._recalculate(po)
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_LINE_REMOVED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values={
                "item_id": item_id,
                "product_id": line.product_id,
                "ordered_quantity": line.ordered_quantity,
            },
            new_values={"total": po.total},
        )

    @classmethod
    async def submit(cls, db: AsyncSession, user: User, po_id: uuid.UUID) -> PurchaseOrder:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        previous = transition("PURCHASE_ORDER", po, "PENDING_APPROVAL")
        approval = await ApprovalService.open_request(
            db,
            organization_id=user.organization_id,
            request_type="PURCHASE_ORDER",
            reference_id=po.id,
            requested_by=po.created_by,
        )
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_SUBMITTED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values={"status": previous},
            new_values={
                "status": po.status,
                "po_number": po.po_number,
                "total": po.total,
                "approval_request_id": approval.id,
            },
            event_type="purchase_order.submitted",
        )
        return po

    @classmethod
    async def approve(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, *, comments: str | None = None
    ) -> PurchaseOrder:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        if po.created_by == user.id:
            raise SeparationOfDutiesViolation(
                "Separation of Duties violation: you cannot approve a purchase order you created."
            )
        previous = transition("PURCHASE_ORDER", po, "APPROVED")
        po.approved_by = user.id
        po.approved_at = datetime.now(UTC)
        await ApprovalService.close_pending_for(
            db,
            organization_id=user.organization_id,
            reference_id=po.id,
            decided_by=user.id,
            approved=True,
            comments=comments,
        )
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_APPROVED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values={"status": previous},
            new_values={
                "status": po.status,
                "approved_by": user.id,
                "po_number": po.po_number,
                "comments": comments,
            },
            event_type="purchase_order.approved",
        )
        return po

    @classmethod
    async def reject(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, *, comments: str
    ) -> PurchaseOrder:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        if po.created_by == user.id:
            raise SeparationOfDutiesViolation(
                "Separation of Duties violation: you cannot decide on a purchase order you created."
            )
        previous = transition("PURCHASE_ORDER", po, "REJECTED")
        await ApprovalService.close_pending_for(
            db,
            organization_id=user.organization_id,
            reference_id=po.id,
            decided_by=user.id,
            approved=False,
            comments=comments,
        )
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_REJECTED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values={"status": previous},
            new_values={"status": po.status, "comments": comments},
            event_type="purchase_order.rejected",
        )
        return po

    @classmethod
    async def cancel(
        cls, db: AsyncSession, user: User, po_id: uuid.UUID, *, reason: str
    ) -> PurchaseOrder:
        po = await cls.get_for_update(db, user.organization_id, po_id)
        if any(i.received_quantity > 0 for i in po.items):
            raise ComplianceViolation(
                "A purchase order with received goods cannot be cancelled.", code="PO_HAS_RECEIPTS"
            )
        previous = transition("PURCHASE_ORDER", po, "CANCELLED")
        if previous == "PENDING_APPROVAL":
            # Withdraw the open approval; the requester withdrawing is not a decision, so no SoD.
            from app.models.approval import ApprovalRequest

            pending = (
                await db.execute(
                    select(ApprovalRequest).where(
                        ApprovalRequest.reference_id == po.id, ApprovalRequest.status == "PENDING"
                    )
                )
            ).scalar_one_or_none()
            if pending is not None:
                transition("APPROVAL_REQUEST", pending, "REJECTED")
                pending.comments = f"Withdrawn: purchase order cancelled. {reason}"
                pending.rejected_at = datetime.now(UTC)
        await LedgerService.record(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            action="PURCHASE_ORDER_CANCELLED",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
            old_values={"status": previous},
            new_values={"status": po.status, "reason": reason},
            event_type="purchase_order.cancelled",
        )
        return po
