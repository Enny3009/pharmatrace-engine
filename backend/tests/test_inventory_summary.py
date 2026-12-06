"""The inventory tiles and the list filters they link to count the same things."""

from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.product import Product
from tests.conftest import TestingSessionLocal, login
from tests.factories import make_stock


@pytest.mark.asyncio
async def test_tiles_match_their_filters(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    owner = await login(client, ctx["admin_email"], ctx["password"])

    usable = await make_stock(org)  # 100 released units, reorder level 10
    held = await make_stock(org, quality_status="QUARANTINED", release_status="UNRELEASED")
    async with TestingSessionLocal() as s:
        empty = Product(
            organization_id=org,
            sku="SKU-NONE",
            name="Never Stocked",
            dosage_form="TABLET",
            storage_type="AMBIENT_15_25C",
            min_temperature=Decimal("15"),
            max_temperature=Decimal("25"),
            reorder_level=Decimal("5"),
        )
        s.add(empty)
        await s.commit()

    summary = (await client.get("/inventory/summary", headers=owner)).json()
    # Units in quarantine = stock of quarantined batches, as the Quarantined filter lists.
    quarantined = (
        await client.get("/inventory", params={"batch_status": "QUARANTINED"}, headers=owner)
    ).json()["items"]
    assert Decimal(summary["total_units_quarantined"]) == sum(
        Decimal(r["quantity_on_hand"]) for r in quarantined
    )

    # Low stock counts usable stock: quarantined units do not keep a product off the list.
    low = (await client.get("/inventory", params={"low_stock": True}, headers=owner)).json()
    low_products = {r["product_id"] for r in low["items"]}
    assert str(held.product_id) in low_products
    assert str(usable.product_id) not in low_products
    # A product with no stock has no rows, so the summary names it.
    assert "Never Stocked" in summary["low_stock_without_stock"]
    assert summary["low_stock_products"] == len(low_products) + len(
        summary["low_stock_without_stock"]
    )


@pytest.mark.asyncio
async def test_count_adjustments_name_what_was_counted(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])
    made = await client.post(
        "/inventory/adjustments",
        json={"inventory_id": str(stock.inventory_id), "actual_quantity": "50", "reason": "Count"},
        headers=staff,
    )
    assert made.status_code == 201, made.text
    row = next(
        a
        for a in (await client.get("/inventory/adjustments", headers=staff)).json()["items"]
        if a["id"] == made.json()["id"]
    )
    assert row["product_id"] == str(stock.product_id)
    assert row["batch_id"] == str(stock.batch_id)
    assert row["storage_location_id"] == str(stock.location_id)
