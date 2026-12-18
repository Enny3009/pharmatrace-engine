from decimal import Decimal

import pytest
from httpx import AsyncClient

from tests.conftest import login
from tests.factories import make_stock


@pytest.mark.asyncio
async def test_supplier_lifecycle_controls_purchasing(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    qa = await login(client, ctx["qa_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])

    created = await client.post(
        "/suppliers",
        json={
            "supplier_code": "sup-alpha",
            "name": "Alpha Pharma",
            "email": "qa@alpha.example.com",
            "country": "DE",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    sup = created.json()
    assert sup["supplier_code"] == "SUP-ALPHA" and sup["compliance_status"] == "PENDING"

    po_body = {
        "supplier_id": sup["id"],
        "po_number": "PO-SUP-1",
        "items": [
            {"product_id": str(stock.product_id), "ordered_quantity": "1", "unit_cost": "1.00"}
        ],
    }
    blocked = await client.post("/purchase-orders", json=po_body, headers=admin)
    assert blocked.json()["error"]["code"] == "UNAPPROVED_SUPPLIER"

    # Approval needs a review first.
    early = await client.post(f"/suppliers/{sup['id']}/approve", json={}, headers=qa)
    assert early.status_code == 409, early.text
    await client.post(f"/suppliers/{sup['id']}/review", json={}, headers=qa)
    assert (await client.post(f"/suppliers/{sup['id']}/approve", json={}, headers=qa)).json()[
        "compliance_status"
    ] == "APPROVED"
    assert (await client.post("/purchase-orders", json=po_body, headers=admin)).status_code == 201

    suspended = await client.post(
        f"/suppliers/{sup['id']}/suspend", json={"reason": "Audit finding"}, headers=qa
    )
    assert suspended.json()["status"] == "SUSPENDED"
    again = await client.post(
        "/purchase-orders", json={**po_body, "po_number": "PO-SUP-2"}, headers=admin
    )
    assert again.json()["error"]["code"] == "UNAPPROVED_SUPPLIER"

    listing = (await client.get("/suppliers?search=alpha&status=SUSPENDED", headers=admin)).json()
    assert listing["total"] == 1
    pos = (await client.get(f"/suppliers/{sup['id']}/purchase-orders", headers=admin)).json()
    assert pos["total"] == 1


@pytest.mark.asyncio
async def test_product_category_and_soft_delete(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    cat = await client.post("/product-categories", json={"name": "Vaccines"}, headers=admin)
    assert cat.status_code == 201
    dup = await client.post("/product-categories", json={"name": "vaccines"}, headers=admin)
    assert dup.json()["error"]["code"] == "CATEGORY_EXISTS"

    product = await client.post(
        "/products",
        json={
            "sku": "vax-001",
            "name": "Influenza Vaccine",
            "dosage_form": "PREFILLED_SYRINGE",
            "storage_type": "REFRIGERATED_2_8C",
            "min_temperature": "2.00",
            "max_temperature": "8.00",
            "reorder_level": "100",
            "maximum_stock_level": "5000",
            "strength": "0.5 mL",
            "category_id": cat.json()["id"],
        },
        headers=admin,
    )
    assert product.status_code == 201, product.text
    pid = product.json()["id"]

    bad_range = await client.patch(
        f"/products/{pid}", json={"min_temperature": "9.00"}, headers=admin
    )
    assert bad_range.json()["error"]["code"] == "INVALID_TEMPERATURE_RANGE"

    in_use = await client.delete(f"/product-categories/{cat.json()['id']}", headers=admin)
    assert in_use.json()["error"]["code"] == "CATEGORY_IN_USE"

    deactivated = await client.delete(f"/products/{pid}", headers=admin)
    assert deactivated.json()["status"] == "INACTIVE"
    active = (await client.get("/products?search=VAX-001", headers=admin)).json()
    assert active["total"] == 0
    everything = (await client.get("/products?search=VAX-001&status=ALL", headers=admin)).json()
    assert everything["total"] == 1


@pytest.mark.asyncio
async def test_warehouse_and_location_guards(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("10"))

    busy_wh = await client.delete(f"/warehouses/{stock.warehouse_id}", headers=admin)
    assert busy_wh.json()["error"]["code"] == "WAREHOUSE_NOT_EMPTY"
    rezone = await client.patch(
        f"/locations/{stock.location_id}",
        json={"temperature_zone": "AMBIENT_15_25C"},
        headers=admin,
    )
    assert rezone.json()["error"]["code"] == "LOCATION_NOT_EMPTY"

    empty = await client.patch(
        f"/locations/{stock.second_location_id}",
        json={"temperature_zone": "FROZEN_MINUS_20C", "name": "Freezer 2"},
        headers=admin,
    )
    assert empty.json()["temperature_zone"] == "FROZEN_MINUS_20C"

    inv = (await client.get(f"/locations/{stock.location_id}/inventory", headers=admin)).json()
    assert len(inv) == 1 and inv[0]["quantity_on_hand"] == "10.0000"
    wh_inv = (await client.get(f"/warehouses/{stock.warehouse_id}/inventory", headers=admin)).json()
    assert wh_inv["total"] == 1


@pytest.mark.asyncio
async def test_user_administration(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])

    created = await client.post(
        "/users",
        json={
            "email": "new.operator@testpharma.com",
            "password": "Operator-Password-2026",
            "first_name": "New",
            "last_name": "Operator",
            "role_name": "WAREHOUSE_STAFF",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    uid = created.json()["id"]
    op_headers = await login(client, "new.operator@testpharma.com", "Operator-Password-2026")

    # Manager lacks user.manage entirely.
    assert (
        await client.patch(f"/users/{uid}/role", json={"role_name": "QA_OFFICER"}, headers=manager)
    ).status_code == 403

    promoted = await client.patch(
        f"/users/{uid}/role", json={"role_name": "QA_OFFICER"}, headers=admin
    )
    assert promoted.json()["role"]["name"] == "QA_OFFICER"

    deactivated = await client.patch(
        f"/users/{uid}/status",
        json={"is_active": False, "reason": "Left the company"},
        headers=admin,
    )
    assert deactivated.json()["is_active"] is False
    assert (await client.get("/auth/me", headers=op_headers)).status_code in (401, 403)

    self_lock = await client.delete(f"/users/{ctx['admin_id']}", headers=admin)
    assert self_lock.json()["error"]["code"] == "SELF_DEACTIVATION_BLOCKED"
    search = (await client.get("/users?search=operator&is_active=false", headers=admin)).json()
    assert search["total"] == 1
