"""
Permanent deletion of unused master data.

Only records nothing refers to may be deleted; anything with history is skipped with the
reason, and nothing it is linked to (readings, orders, batches) is touched.
"""

import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.product import Product, ProductCategory
from app.models.warehouse import StorageLocation, Warehouse
from tests.conftest import TestingSessionLocal, login
from tests.factories import make_stock, make_supplier


async def _unused_product(org_id: uuid.UUID, category_id: uuid.UUID | None = None) -> uuid.UUID:
    async with TestingSessionLocal() as session:
        p = Product(
            organization_id=org_id,
            sku=f"SKU-DEL-{uuid.uuid4().hex[:6]}",
            name="Unused Test Product",
            dosage_form="VIAL",
            storage_type="REFRIGERATED_2_8C",
            min_temperature=Decimal("2.00"),
            max_temperature=Decimal("8.00"),
            reorder_level=Decimal("0"),
            category_id=category_id,
        )
        session.add(p)
        await session.commit()
        return p.id


async def _category(org_id: uuid.UUID) -> uuid.UUID:
    async with TestingSessionLocal() as session:
        c = ProductCategory(organization_id=org_id, name=f"Category {uuid.uuid4().hex[:6]}")
        session.add(c)
        await session.commit()
        return c.id


async def _empty_warehouse(org_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    async with TestingSessionLocal() as session:
        wh = Warehouse(
            organization_id=org_id, code=f"WH-DEL-{uuid.uuid4().hex[:4]}", name="Mistake"
        )
        session.add(wh)
        await session.flush()
        loc = StorageLocation(
            warehouse_id=wh.id,
            code="TMP-01",
            zone="T",
            shelf="1",
            bin="1",
            temperature_zone="AMBIENT_15_25C",
            capacity=Decimal("10"),
        )
        session.add(loc)
        await session.commit()
        return wh.id, loc.id


@pytest.mark.asyncio
async def test_only_unused_records_are_deleted(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    admin = await login(client, ctx["admin_email"], ctx["password"])
    stock = await make_stock(org)

    # Products: the stocked one is kept, the unused one goes, an unknown id is reported.
    unused = await _unused_product(org)
    missing = uuid.uuid4()
    res = await client.post(
        "/products/delete",
        json={"ids": [str(stock.product_id), str(unused), str(missing)]},
        headers=admin,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert [d["id"] for d in body["deleted"]] == [str(unused)]
    skipped = {s["id"]: s for s in body["skipped"]}
    assert "batches" in skipped[str(stock.product_id)]["reason"]
    assert "stock records" in skipped[str(stock.product_id)]["reason"]
    assert "Deactivate it instead" in skipped[str(stock.product_id)]["reason"]
    assert skipped[str(missing)]["reason"] == "Not found."
    assert (await client.get(f"/products/{unused}", headers=admin)).status_code == 404
    assert (await client.get(f"/products/{stock.product_id}", headers=admin)).status_code == 200

    # Categories: one still used by a product is kept (deleting would blank the product's category).
    used_cat, empty_cat = await _category(org), await _category(org)
    await _unused_product(org, category_id=used_cat)
    res = (
        await client.post(
            "/product-categories/delete",
            json={"ids": [str(used_cat), str(empty_cat)]},
            headers=admin,
        )
    ).json()
    assert [d["id"] for d in res["deleted"]] == [str(empty_cat)]
    assert "products" in res["skipped"][0]["reason"]

    # Locations: the one holding stock is kept, the empty one goes.
    res = (
        await client.post(
            "/warehouses/locations/delete",
            json={"ids": [str(stock.location_id), str(stock.second_location_id)]},
            headers=admin,
        )
    ).json()
    assert [d["id"] for d in res["deleted"]] == [str(stock.second_location_id)]
    assert "stock records" in res["skipped"][0]["reason"]

    # Warehouses: the stocked one is kept; an empty one goes together with its unused location.
    wh_id, loc_id = await _empty_warehouse(org)
    res = (
        await client.post(
            "/warehouses/delete", json={"ids": [str(stock.warehouse_id), str(wh_id)]}, headers=admin
        )
    ).json()
    assert [d["id"] for d in res["deleted"]] == [str(wh_id)]
    assert res["skipped"][0]["id"] == str(stock.warehouse_id)
    async with TestingSessionLocal() as session:
        assert await session.get(StorageLocation, loc_id) is None

    # Suppliers: one with a purchase order is kept (and so is the order); an unused one goes.
    ordered, idle = await make_supplier(org), await make_supplier(org)
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(ordered),
            "po_number": f"PO-DEL-{uuid.uuid4().hex[:6]}",
            "items": [
                {"product_id": str(stock.product_id), "ordered_quantity": "5", "unit_cost": "1"}
            ],
        },
        headers=admin,
    )
    assert po.status_code == 201, po.text
    res = (
        await client.post(
            "/suppliers/delete", json={"ids": [str(ordered), str(idle)]}, headers=admin
        )
    ).json()
    assert [d["id"] for d in res["deleted"]] == [str(idle)]
    assert "purchase orders" in res["skipped"][0]["reason"]
    assert (
        await client.get(f"/purchase-orders/{po.json()['id']}", headers=admin)
    ).status_code == 200

    # Every deletion is in the audit ledger, with a snapshot of what was removed.
    trail = (
        await client.get("/audit-ledger", params={"action": "product deleted"}, headers=admin)
    ).json()["items"]
    entry = next(e for e in trail if e["entity_id"] == str(unused))
    assert entry["old_values"]["name"] == "Unused Test Product"


@pytest.mark.asyncio
async def test_deleting_needs_the_manage_permission(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    product_id = await _unused_product(ctx["organization_id"])
    res = await client.post("/products/delete", json={"ids": [str(product_id)]}, headers=staff)
    assert res.status_code == 403
    assert (await client.post("/products/delete", json={"ids": []}, headers=staff)).status_code in (
        403,
        422,
    )
