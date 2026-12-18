"""
Unified approval workflow.

Controlled operations (PO approval, large inventory adjustments, stock transfers) open an
``ApprovalRequest`` when they need a second person. Deciding that request - either through
``/approvals/{id}/approve|reject`` or through the entity's own endpoint - runs the same code:

* Separation of Duties: the requester can never decide their own request.
* The approval request and the referenced entity move through their state machines together.
* The decision, the side effect, the audit entries and outbox events commit atomically.

Services in this module ``flush`` but never ``commit``: the API layer owns the transaction.
"""

import uuid
from datetime import UTC, datetime

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFound, SeparationOfDutiesViolation
from app.core.state_machine import transition
from app.models.approval import ApprovalRequest
from app.models.user import User
from app.services.ledger_service import LedgerService


class ApprovalService:
    @staticmethod
    async def open_request(
        db: AsyncSession,
        *,
        organization_id: uuid.UUID,
        request_type: str,
        reference_id: uuid.UUID,
        requested_by: uuid.UUID,
        reference_type: str | None = None,
    ) -> ApprovalRequest:
        req = ApprovalRequest(
            organization_id=organization_id,
            request_type=request_type,
            reference_type=reference_type or request_type,
            reference_id=reference_id,
            requested_by=requested_by,
            status="PENDING",
        )
        db.add(req)
        await db.flush()
        await LedgerService.emit_event(
            db,
            organization_id=organization_id,
            event_type="approval.requested",
            aggregate_type="APPROVAL_REQUEST",
            aggregate_id=req.id,
            payload={
                "request_type": request_type,
                "reference_id": reference_id,
                "requested_by": requested_by,
            },
        )
        return req

    @staticmethod
    async def close_pending_for(
        db: AsyncSession,
        *,
        organization_id: uuid.UUID,
        reference_id: uuid.UUID,
        decided_by: uuid.UUID,
        approved: bool,
        comments: str | None = None,
    ) -> ApprovalRequest | None:
        """Closes the open approval request for an entity decided via its own endpoint."""
        req = (
            await db.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.organization_id == organization_id,
                    ApprovalRequest.reference_id == reference_id,
                    ApprovalRequest.status == "PENDING",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            return None
        if req.requested_by == decided_by:
            raise SeparationOfDutiesViolation(
                "Separation of Duties: a user cannot decide a request they raised."
            )
        transition("APPROVAL_REQUEST", req, "APPROVED" if approved else "REJECTED")
        req.assigned_to = decided_by
        req.comments = comments or req.comments
        now = datetime.now(UTC)
        if approved:
            req.approved_at = now
        else:
            req.rejected_at = now
        return req

    @classmethod
    async def decide(
        cls,
        db: AsyncSession,
        redis: aioredis.Redis,
        *,
        approver: User,
        approval_id: uuid.UUID,
        approve: bool,
        comments: str,
    ) -> ApprovalRequest:
        # Deferred imports: entity services call back into this module.
        from app.services.adjustment_service import AdjustmentService
        from app.services.purchase_order_service import PurchaseOrderService
        from app.services.transfer_service import TransferService

        req = (
            await db.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.id == approval_id,
                    ApprovalRequest.organization_id == approver.organization_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            raise ResourceNotFound("Approval request not found.")
        if req.requested_by == approver.id:
            raise SeparationOfDutiesViolation(
                "Separation of Duties: a user cannot decide a request they raised."
            )

        # Run the domain side effect first; it closes this request via close_pending_for.
        org = approver.organization_id
        ref = req.reference_id
        match (req.request_type, approve):
            case ("PURCHASE_ORDER", True):
                await PurchaseOrderService.approve(db, approver, ref, comments=comments)
            case ("PURCHASE_ORDER", False):
                await PurchaseOrderService.reject(db, approver, ref, comments=comments)
            case ("INVENTORY_ADJUSTMENT", True):
                await AdjustmentService.approve(db, redis, approver, ref, comments=comments)
            case ("INVENTORY_ADJUSTMENT", False):
                await AdjustmentService.reject(db, approver, ref, comments=comments)
            case ("STOCK_TRANSFER", True):
                await TransferService.approve(db, approver, ref, comments=comments)
            case ("STOCK_TRANSFER", False):
                await TransferService.cancel(db, approver, ref, reason=comments)
            case _:
                # Request types without a domain side effect are decided directly.
                await cls.close_pending_for(
                    db,
                    organization_id=org,
                    reference_id=ref,
                    decided_by=approver.id,
                    approved=approve,
                    comments=comments,
                )

        await db.refresh(req)
        await LedgerService.record(
            db,
            organization_id=org,
            user_id=approver.id,
            action="APPROVAL_REQUEST_APPROVED" if approve else "APPROVAL_REQUEST_REJECTED",
            entity_type="APPROVAL_REQUEST",
            entity_id=req.id,
            old_values={"status": "PENDING"},
            new_values={
                "status": req.status,
                "comments": comments,
                "request_type": req.request_type,
                "reference_id": ref,
            },
            event_type="approval.approved" if approve else "approval.rejected",
        )
        return req
