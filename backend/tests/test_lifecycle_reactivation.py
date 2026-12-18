"""Deactivate / reactivate rules for master data, and what a signature records."""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from app.models.inventory import Inventory
from tests.conftest import TestingSessionLocal, login
from tests.factories import make_stock, make_supplier


async def _empty(inventory_id) -> None:  # noqa: ANN001
    async with TestingSessionLocal() as s:
        await s.execute(
            update(Inventory)
            .where(Inventory.id == inventory_id)
            .values(quantity_on_hand=Decimal(0), quantity_available=Decimal(0))
        )
        await s.commit()


@pytest.mark.asyncio
async def test_product_with_stock_cannot_be_deactivated_and_can_come_back(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("12"))

    blocked = await client.delete(f"/products/{stock.product_id}", headers=admin)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PRODUCT_HAS_STOCK"
    assert "12 units" in blocked.json()["error"]["message"]

    await _empty(stock.inventory_id)
    gone = await client.delete(f"/products/{stock.product_id}", headers=admin)
    assert gone.status_code == 200 and gone.json()["status"] == "INACTIVE"

    back = await client.post(f"/products/{stock.product_id}/reactivate", headers=admin)
    assert back.status_code == 200 and back.json()["status"] == "ACTIVE"
    again = await client.post(f"/products/{stock.product_id}/reactivate", headers=admin)
    assert again.json()["error"]["code"] == "NO_CHANGE"


@pytest.mark.asyncio
async def test_product_on_open_purchase_order_cannot_be_deactivated(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])
    await _empty(stock.inventory_id)
    supplier_id = await make_supplier(ctx["organization_id"])
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier_id),
            "po_number": "PO-OPEN-1",
            "items": [
                {"product_id": str(stock.product_id), "ordered_quantity": "5", "unit_cost": "1"}
            ],
        },
        headers=admin,
    )
    assert po.status_code == 201, po.text

    blocked = await client.delete(f"/products/{stock.product_id}", headers=admin)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PRODUCT_ON_OPEN_ORDER"


@pytest.mark.asyncio
async def test_reactivation_respects_the_parent_record(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])
    await _empty(stock.inventory_id)

    # Location under an inactive warehouse stays inactive until the warehouse is back.
    assert (
        await client.delete(f"/locations/{stock.location_id}", headers=admin)
    ).status_code == 200
    assert (
        await client.delete(f"/warehouses/{stock.warehouse_id}", headers=admin)
    ).status_code == 200
    refused = await client.post(f"/locations/{stock.location_id}/reactivate", headers=admin)
    assert refused.json()["error"]["code"] == "WAREHOUSE_INACTIVE"
    wh = await client.post(f"/warehouses/{stock.warehouse_id}/reactivate", headers=admin)
    assert wh.status_code == 200 and wh.json()["status"] == "ACTIVE"
    loc = await client.post(f"/locations/{stock.location_id}/reactivate", headers=admin)
    assert loc.status_code == 200 and loc.json()["status"] == "ACTIVE"

    # Product under an inactive category stays inactive until the category is back.
    cat = (
        await client.post("/product-categories", json={"name": "Vaccines X"}, headers=admin)
    ).json()
    moved = await client.patch(
        f"/products/{stock.product_id}", json={"category_id": cat["id"]}, headers=admin
    )
    assert moved.status_code == 200, moved.text
    assert (await client.delete(f"/products/{stock.product_id}", headers=admin)).status_code == 200
    assert (
        await client.delete(f"/product-categories/{cat['id']}", headers=admin)
    ).status_code == 200
    refused = await client.post(f"/products/{stock.product_id}/reactivate", headers=admin)
    assert refused.json()["error"]["code"] == "CATEGORY_INACTIVE"
    assert (
        await client.post(f"/product-categories/{cat['id']}/reactivate", headers=admin)
    ).status_code == 200
    assert (
        await client.post(f"/products/{stock.product_id}/reactivate", headers=admin)
    ).status_code == 200


@pytest.mark.asyncio
async def test_signature_records_signer_name_and_reason(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    qa = await login(client, ctx["qa_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])
    held = await client.post(
        f"/batches/{stock.batch_id}/quarantine",
        json={
            "reauth_password": ctx["password"],
            "signature_meaning": "QUARANTINE_HOLD",
            "reason": "Carton seal broken on arrival",
        },
        headers=qa,
    )
    assert held.status_code == 200, held.text

    genealogy = (await client.get(f"/batches/{stock.batch_id}/genealogy", headers=qa)).json()
    [sig] = genealogy["signatures"]
    assert sig["reason"] == "Carton seal broken on arrival"
    assert sig["signer_name"] == "Qa Officer Tester"
