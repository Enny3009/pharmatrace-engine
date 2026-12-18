from datetime import date, timedelta

import pytest
from httpx import AsyncClient

from tests.conftest import login
from tests.factories import make_stock, make_supplier


async def _approved_po(
    client: AsyncClient, ctx: dict, stock, qty: str = "100", number: str = "PO-RCV-1"
) -> str:  # noqa: ANN001
    admin = await login(client, ctx["admin_email"], ctx["password"])
    qa = await login(client, ctx["qa_email"], ctx["password"])
    supplier = await make_supplier(ctx["organization_id"])
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier),
            "po_number": number,
            "items": [
                {"product_id": str(stock.product_id), "ordered_quantity": qty, "unit_cost": "2.50"}
            ],
        },
        headers=admin,
    )
    po_id = po.json()["id"]
    await client.post(f"/purchase-orders/{po_id}/submit", headers=admin)
    assert (await client.post(f"/purchase-orders/{po_id}/approve", headers=qa)).status_code == 200
    return po_id


def _batch(number: str = "B-RCV-1") -> dict:
    return {
        "batch_number": number,
        "lot_number": "LOT-RCV-1",
        "manufacturing_date": (date.today() - timedelta(days=5)).isoformat(),
        "expiry_date": (date.today() + timedelta(days=200)).isoformat(),
    }


@pytest.mark.asyncio
async def test_draft_po_editing_recalculates_totals(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])
    other = await make_stock(ctx["organization_id"])
    supplier = await make_supplier(ctx["organization_id"])
    po = (
        await client.post(
            "/purchase-orders",
            json={
                "supplier_id": str(supplier),
                "po_number": "PO-EDIT-1",
                "tax": "5.00",
                "items": [
                    {
                        "product_id": str(stock.product_id),
                        "ordered_quantity": "10",
                        "unit_cost": "2.00",
                    }
                ],
            },
            headers=admin,
        )
    ).json()
    assert po["subtotal"] == "20.00" and po["total"] == "25.00"

    line = await client.post(
        f"/purchase-orders/{po['id']}/items",
        json={"product_id": str(other.product_id), "ordered_quantity": "5", "unit_cost": "4.00"},
        headers=admin,
    )
    assert line.status_code == 201 and line.json()["total_cost"] == "20.00"
    refreshed = (await client.get(f"/purchase-orders/{po['id']}", headers=admin)).json()
    assert refreshed["subtotal"] == "40.00" and refreshed["total"] == "45.00"

    await client.post(f"/purchase-orders/{po['id']}/submit", headers=admin)
    locked = await client.patch(
        f"/purchase-orders/{po['id']}", json={"notes": "late change"}, headers=admin
    )
    assert locked.json()["error"]["code"] == "PO_NOT_EDITABLE"


@pytest.mark.asyncio
async def test_receiving_controls_and_partial_acceptance(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    po_id = await _approved_po(client, ctx, stock, qty="100")
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    qa = await login(client, ctx["qa_email"], ctx["password"])
    line = {
        "product_id": str(stock.product_id),
        "storage_location_id": str(stock.second_location_id),
    }

    over = await client.post(
        f"/purchase-orders/{po_id}/receipts",
        json={
            "warehouse_id": str(stock.warehouse_id),
            "receipt_number": "GR-OVER",
            "items": [{**line, "quantity_received": "150"}],
        },
        headers=staff,
    )
    assert over.json()["error"]["code"] == "OVER_DELIVERY"

    gr = await client.post(
        f"/purchase-orders/{po_id}/receipts",
        json={
            "warehouse_id": str(stock.warehouse_id),
            "receipt_number": "GR-1",
            "items": [{**line, "quantity_received": "60"}],
        },
        headers=staff,
    )
    assert gr.status_code == 201, gr.text
    gr_id = gr.json()["id"]

    # The receiver may not inspect their own delivery (warehouse staff also lacks the permission).
    assert (
        await client.post(
            f"/goods-receipts/{gr_id}/inspect", json={"result": "PASSED"}, headers=staff
        )
    ).status_code == 403

    early_accept = await client.post(f"/goods-receipts/{gr_id}/accept", json=_batch(), headers=qa)
    assert early_accept.json()["error"]["code"] == "INSPECTION_REQUIRED"

    insp = await client.post(
        f"/goods-receipts/{gr_id}/inspect",
        json={"result": "CONDITIONAL", "notes": "2 cartons crushed"},
        headers=qa,
    )
    assert insp.status_code == 201
    item_id = gr.json()["items"][0]["id"]
    accepted = await client.post(
        f"/goods-receipts/{gr_id}/accept",
        json={**_batch(), "accepted_quantities": [{"item_id": item_id, "quantity": "55"}]},
        headers=qa,
    )
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["status"] == "PARTIALLY_ACCEPTED"
    assert body["items"][0]["quantity_accepted"] == "55.0000"
    assert body["items"][0]["quantity_rejected"] == "5.0000"

    po = (await client.get(f"/purchase-orders/{po_id}", headers=qa)).json()
    assert po["status"] == "PARTIALLY_RECEIVED"
    assert po["items"][0]["received_quantity"] == "55.0000"

    # Split delivery of the same lot tops up the same batch.
    gr2 = await client.post(
        "/receipts",  # guideline-2 alias
        json={
            "purchase_order_id": po_id,
            "warehouse_id": str(stock.warehouse_id),
            "receipt_number": "GR-2",
            "items": [{**line, "quantity_received": "45"}],
        },
        headers=staff,
    )
    assert gr2.status_code == 201, gr2.text
    passed = await client.post(
        f"/receipts/{gr2.json()['id']}/inspect", json={"result": "PASSED", **_batch()}, headers=qa
    )
    assert passed.status_code == 201, passed.text
    batches = (await client.get("/batches?batch_number=B-RCV-1", headers=qa)).json()["items"]
    assert len(batches) == 1 and batches[0]["quantity_received"] == "100.0000"
    assert (await client.get(f"/purchase-orders/{po_id}", headers=qa)).json()[
        "status"
    ] == "RECEIVED"


@pytest.mark.asyncio
async def test_inspection_router_and_rejection(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    po_id = await _approved_po(client, ctx, stock, qty="20", number="PO-INSP-1")
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    qa = await login(client, ctx["qa_email"], ctx["password"])
    line = {
        "product_id": str(stock.product_id),
        "storage_location_id": str(stock.second_location_id),
        "quantity_received": "10",
    }

    gr_ok = (
        await client.post(
            f"/purchase-orders/{po_id}/receipts",
            json={
                "warehouse_id": str(stock.warehouse_id),
                "receipt_number": "GR-I1",
                "items": [line],
            },
            headers=staff,
        )
    ).json()
    opened = await client.post(
        "/inspections",
        json={"goods_receipt_id": gr_ok["id"], "inspection_type": "VISUAL"},
        headers=qa,
    )
    assert opened.json()["result"] == "PENDING"
    passed = await client.post(
        f"/inspections/{opened.json()['id']}/pass", json={**_batch("B-INSP-1")}, headers=qa
    )
    assert passed.status_code == 200, passed.text
    assert passed.json()["batch_id"] is not None

    quarantine = await client.post(
        f"/inspections/{opened.json()['id']}/quarantine",
        json={"reason": "Seal integrity doubt"},
        headers=qa,
    )
    assert quarantine.json()["result"] == "CONDITIONAL"
    batch = (await client.get(f"/batches/{passed.json()['batch_id']}", headers=qa)).json()
    assert batch["quality_status"] == "QUARANTINED"

    gr_bad = (
        await client.post(
            f"/purchase-orders/{po_id}/receipts",
            json={
                "warehouse_id": str(stock.warehouse_id),
                "receipt_number": "GR-I2",
                "items": [line],
            },
            headers=staff,
        )
    ).json()
    opened2 = (
        await client.post("/inspections", json={"goods_receipt_id": gr_bad["id"]}, headers=qa)
    ).json()
    failed = await client.post(
        f"/inspections/{opened2['id']}/fail",
        json={"reason": "Temperature logger shows breach"},
        headers=qa,
    )
    assert failed.json()["result"] == "FAILED"
    assert (await client.get(f"/goods-receipts/{gr_bad['id']}", headers=qa)).json()[
        "status"
    ] == "REJECTED"
