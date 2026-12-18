"""
End-to-end cGMP flow:
PO draft -> submit -> approve (SoD) -> goods receipt -> inspection (batch PENDING, not issuable)
-> 21 CFR Part 11 release (re-auth + SoD on inspector) -> FEFO-visible and issuable.
"""

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.audit import AuditLedger
from app.models.inventory import Inventory
from app.models.outbox import OutboxEvent
from app.services.audit_service import AuditService
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock, make_supplier


@pytest.mark.asyncio
async def test_po_to_release_to_issue(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    pw = ctx["password"]
    admin = await login(client, ctx["admin_email"], pw)
    qa = await login(client, ctx["qa_email"], pw)
    staff = await login(client, ctx["warehouse_email"], pw)

    base = await make_stock(org)  # reuse its warehouse/location/product
    supplier_id = await make_supplier(org)

    # --- Procurement with Separation of Duties ---
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier_id),
            "po_number": "PO-E2E-0001",
            "items": [
                {
                    "product_id": str(base.product_id),
                    "ordered_quantity": "200",
                    "unit_cost": "12.50",
                }
            ],
        },
        headers=admin,
    )
    assert po.status_code == 201, po.text
    po_id = po.json()["id"]
    assert (await client.post(f"/purchase-orders/{po_id}/submit", headers=admin)).status_code == 200
    self_approve = await client.post(f"/purchase-orders/{po_id}/approve", headers=admin)
    assert self_approve.json()["error"]["code"] == "CANNOT_APPROVE_OWN_WORK"
    assert (await client.post(f"/purchase-orders/{po_id}/approve", headers=qa)).status_code == 200

    # --- Receiving & inspection ---
    gr = await client.post(
        "/goods-receipts",
        json={
            "purchase_order_id": po_id,
            "warehouse_id": str(base.warehouse_id),
            "receipt_number": "GR-E2E-0001",
            "items": [
                {
                    "product_id": str(base.product_id),
                    "storage_location_id": str(base.second_location_id),
                    "quantity_received": "200",
                }
            ],
        },
        headers=staff,
    )
    assert gr.status_code == 201, gr.text

    insp = await client.post(
        f"/goods-receipts/{gr.json()['id']}/inspect",
        json={
            "result": "PASSED",
            "batch_number": "BATCH-E2E-01",
            "lot_number": "LOT-E2E-01",
            "manufacturing_date": (date.today() - timedelta(days=10)).isoformat(),
            "expiry_date": (date.today() + timedelta(days=30)).isoformat(),
        },
        headers=qa,
    )
    assert insp.status_code == 201, insp.text

    batches = (await client.get("/batches?batch_number=BATCH-E2E-01", headers=admin)).json()[
        "items"
    ]
    batch = next(b for b in batches if b["batch_number"] == "BATCH-E2E-01")
    assert batch["quality_status"] == "PENDING"
    assert batch["release_status"] == "UNRELEASED"

    async with TestingSessionLocal() as s:
        new_inv_id = (
            await s.execute(select(Inventory.id).where(Inventory.batch_id == batch["id"]))
        ).scalar_one()

    blocked = await client.post(
        "/stock-movements/issue", json=issue_payload(new_inv_id, "5"), headers=staff
    )
    assert blocked.json()["error"]["code"] == "BATCH_NOT_RELEASED"

    # --- 21 CFR Part 11 release ---
    release_body = {
        "reauth_password": pw,
        "signature_meaning": "FINAL_RELEASE",
        "release_notes": "CoA reviewed, all specs met.",
    }

    bad_pw = await client.post(
        f"/batches/{batch['id']}/release",
        json={**release_body, "reauth_password": "wrong"},
        headers=admin,
    )
    assert bad_pw.status_code == 401
    assert bad_pw.json()["error"]["code"] == "SIGNATURE_REAUTH_FAILED"

    wrong_meaning = await client.post(
        f"/batches/{batch['id']}/release",
        json={**release_body, "signature_meaning": "QUARANTINE_HOLD"},
        headers=admin,
    )
    assert wrong_meaning.json()["error"]["code"] == "INVALID_SIGNATURE_MEANING"

    # QA officer inspected (created) the batch -> may not release it.
    sod = await client.post(f"/batches/{batch['id']}/release", json=release_body, headers=qa)
    assert sod.status_code == 403
    assert sod.json()["error"]["code"] == "CANNOT_APPROVE_OWN_WORK"

    released = await client.post(
        f"/batches/{batch['id']}/release", json=release_body, headers=admin
    )
    assert released.status_code == 200, released.text
    sig = released.json()["signature"]
    assert sig["signature_meaning"] == "FINAL_RELEASE"
    assert len(sig["snapshot_payload_hash"]) == 64

    again = await client.post(f"/batches/{batch['id']}/release", json=release_body, headers=admin)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    # --- FEFO now prefers the new, sooner-expiring batch; issuance works ---
    fefo = await client.get(f"/products/{base.product_id}/fefo?quantity=10", headers=staff)
    assert fefo.json()["allocations"][0]["batch_number"] == "BATCH-E2E-01"
    ok = await client.post(
        "/stock-movements/issue", json=issue_payload(new_inv_id, "5"), headers=staff
    )
    assert ok.status_code == 201

    # --- The whole story is in the audit trail, the chain verifies, events are queued ---
    async with TestingSessionLocal() as s:
        actions = set(
            (
                await s.execute(
                    select(AuditLedger.action).where(AuditLedger.organization_id == org)
                )
            ).scalars()
        )
        assert {
            "PURCHASE_ORDER_CREATED",
            "PURCHASE_ORDER_SUBMITTED",
            "PURCHASE_ORDER_APPROVED",
            "GOODS_RECEIVED",
            "GOODS_RECEIPT_INSPECTED",
            "BATCH_CREATED",
            "UNAUTHORIZED_SIGNATURE_ATTEMPT",
            "SOD_VIOLATION_BLOCKED",
            "BATCH_FINAL_RELEASE_21CFR",
            "STOCK_ISSUED",
        } <= actions
        events = set(
            (
                await s.execute(
                    select(OutboxEvent.event_type).where(OutboxEvent.organization_id == org)
                )
            ).scalars()
        )
        assert {
            "purchase_order.created",
            "purchase_order.approved",
            "batch.created",
            "batch.released",
            "inventory.issued",
        } <= events
        assert (await AuditService.verify_chain_integrity(s, org))["verified"] is True


@pytest.mark.asyncio
async def test_audit_action_search_matches_words(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    admin = await login(client, ctx["admin_email"], ctx["password"])
    base = await make_stock(org)
    supplier_id = await make_supplier(org)
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier_id),
            "po_number": "PO-AUDIT-SEARCH",
            "items": [
                {"product_id": str(base.product_id), "ordered_quantity": "5", "unit_cost": "1"}
            ],
        },
        headers=admin,
    )
    assert po.status_code == 201, po.text

    for term in (
        "PURCHASE_ORDER_CREATED",
        "purchase_order.created",
        "purchase order created",
        "order created",
    ):
        res = await client.get("/audit-ledger", params={"action": term}, headers=admin)
        assert res.status_code == 200, res.text
        actions = {row["action"] for row in res.json()["items"]}
        assert actions == {"PURCHASE_ORDER_CREATED"}, (term, actions)

    res = await client.get("/audit-ledger", params={"action": "no such action"}, headers=admin)
    assert res.json()["items"] == []
