import uuid

import pytest
from httpx import AsyncClient

from app.core.security import hash_password
from app.models.organization import Organization
from tests.conftest import TestingSessionLocal, _make_user, login
from tests.factories import issue_payload, make_stock, make_supplier


@pytest.mark.asyncio
async def test_missing_permission_returns_structured_403(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    res = await client.get("/audit-ledger", headers=staff)
    assert res.status_code == 403
    err = res.json()["error"]
    assert err["code"] == "INSUFFICIENT_PERMISSIONS"
    assert err["details"]["missing"] == ["audit.read"]


@pytest.mark.asyncio
async def test_revoking_a_permission_takes_effect_on_existing_tokens(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    admin = await login(client, ctx["admin_email"], ctx["password"])
    staff = await login(
        client, ctx["warehouse_email"], ctx["password"]
    )  # token issued BEFORE the change

    assert (
        await client.post(
            "/stock-movements/issue", json=issue_payload(stock.inventory_id), headers=staff
        )
    ).status_code == 201

    roles = (await client.get("/roles", headers=admin)).json()
    wh_role = next(r for r in roles if r["name"] == "WAREHOUSE_STAFF")
    reduced = [p for p in wh_role["permissions"] if p != "inventory.issue"]
    put = await client.put(
        f"/roles/{wh_role['id']}/permissions", json={"permissions": reduced}, headers=admin
    )
    assert put.status_code == 200
    assert "inventory.issue" not in put.json()["permissions"]

    denied = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id), headers=staff
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["details"]["missing"] == ["inventory.issue"]


@pytest.mark.asyncio
async def test_privilege_escalation_is_blocked(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])

    # A delegated "user admin" role that may manage roles but cannot release batches.
    created = await client.post(
        "/roles",
        json={
            "name": "ROLE_STEWARD",
            "permissions": ["role.read", "role.manage", "inventory.read"],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text

    async with TestingSessionLocal() as s:
        from sqlalchemy import select

        from app.models.user import User

        steward = await _make_user(
            s, ctx["organization_id"], "VIEWER", hash_password(ctx["password"])
        )
        steward.email = f"steward-{uuid.uuid4().hex[:6]}@testpharma.com"
        await s.flush()
        steward.role_id = uuid.UUID(created.json()["id"])
        await s.commit()
        steward_email = (
            await s.execute(select(User.email).where(User.id == steward.id))
        ).scalar_one()

    steward_h = await login(client, steward_email, ctx["password"])
    escalate = await client.put(
        f"/roles/{created.json()['id']}/permissions",
        json={"permissions": ["role.read", "role.manage", "inventory.read", "batch.release"]},
        headers=steward_h,
    )
    assert escalate.status_code == 403
    assert escalate.json()["error"]["code"] == "PRIVILEGE_ESCALATION_BLOCKED"
    assert escalate.json()["error"]["details"]["not_held"] == ["batch.release"]


@pytest.mark.asyncio
async def test_system_roles_are_protected(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    roles = (await client.get("/roles", headers=admin)).json()
    qa_role = next(r for r in roles if r["name"] == "QA_OFFICER")
    res = await client.delete(f"/roles/{qa_role['id']}", headers=admin)
    assert res.json()["error"]["code"] == "SYSTEM_ROLE_PROTECTED"
    dup = await client.post("/roles", json={"name": "admin", "permissions": []}, headers=admin)
    assert dup.json()["error"]["code"] == "ROLE_NAME_RESERVED"


@pytest.mark.asyncio
async def test_tenant_isolation(client: AsyncClient, test_auth_context: dict) -> None:
    """A user from another organization can neither read nor mutate this tenant's records."""
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    supplier_id = await make_supplier(ctx["organization_id"])
    admin = await login(client, ctx["admin_email"], ctx["password"])
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier_id),
            "po_number": "PO-ISO-1",
            "items": [
                {"product_id": str(stock.product_id), "ordered_quantity": "5", "unit_cost": "1.00"}
            ],
        },
        headers=admin,
    )
    po_id = po.json()["id"]

    intruder_org = uuid.uuid4()
    async with TestingSessionLocal() as s:
        s.add(
            Organization(
                id=intruder_org,
                name="Rival",
                legal_name="Rival",
                license_number=f"R-{intruder_org.hex[:8]}",
                genesis_hash="b" * 64,
            )
        )
        await s.flush()
        intruder = await _make_user(s, intruder_org, "ADMIN", hash_password(ctx["password"]))
        await s.commit()
        intruder_email = intruder.email
    rival = await login(client, intruder_email, ctx["password"])

    assert (await client.get(f"/purchase-orders/{po_id}", headers=rival)).status_code == 404
    assert (await client.post(f"/purchase-orders/{po_id}/submit", headers=rival)).status_code == 404
    issue = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id), headers=rival
    )
    assert issue.status_code == 404
    listing = (await client.get("/purchase-orders", headers=rival)).json()
    assert listing["total"] == 0
    # Same PO number is fine in a different tenant (unique per organization).
    rival_supplier = await make_supplier(intruder_org)
    rival_stock = await make_stock(intruder_org)
    same_number = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(rival_supplier),
            "po_number": "PO-ISO-1",
            "items": [
                {
                    "product_id": str(rival_stock.product_id),
                    "ordered_quantity": "1",
                    "unit_cost": "1.00",
                }
            ],
        },
        headers=rival,
    )
    assert same_number.status_code == 201, same_number.text
