from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.audit import AuditLedger
from app.models.inventory import Inventory
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock


def _signed(
    meaning: str, password: str, reason: str = "Deviation DEV-2026-014 under review"
) -> dict:
    return {"reauth_password": password, "signature_meaning": meaning, "reason": reason}


@pytest.mark.asyncio
async def test_quarantine_hold_and_lift_with_esignature(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("40"))
    qa = await login(client, ctx["qa_email"], ctx["password"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])

    wrong = await client.post(
        f"/batches/{stock.batch_id}/quarantine", json=_signed("QUARANTINE_HOLD", "nope"), headers=qa
    )
    assert wrong.json()["error"]["code"] == "SIGNATURE_REAUTH_FAILED"
    meaning = await client.post(
        f"/batches/{stock.batch_id}/quarantine", json=_signed("RECALL", ctx["password"]), headers=qa
    )
    assert meaning.json()["error"]["code"] == "INVALID_SIGNATURE_MEANING"

    held = await client.post(
        f"/batches/{stock.batch_id}/quarantine",
        json=_signed("QUARANTINE_HOLD", ctx["password"]),
        headers=qa,
    )
    assert held.status_code == 200, held.text
    assert held.json()["batch"]["quality_status"] == "QUARANTINED"
    assert held.json()["signature"]["signature_meaning"] == "QUARANTINE_HOLD"

    async with TestingSessionLocal() as s:
        inv = (
            await s.execute(select(Inventory).where(Inventory.id == stock.inventory_id))
        ).scalar_one()
        assert inv.quantity_quarantined == Decimal("40.0000")

    fefo = (
        await client.get(
            f"/inventory/fefo-recommendation?product_id={stock.product_id}&quantity=1",
            headers=staff,
        )
    ).json()
    assert fefo["allocations"] == []
    blocked = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "1"), headers=staff
    )
    assert blocked.json()["error"]["code"] == "BATCH_QUARANTINED"

    lifted = await client.post(
        f"/batches/{stock.batch_id}/lift-quarantine",
        json=_signed("QUARANTINE_RELEASE", ctx["password"], "Investigation closed: no impact"),
        headers=qa,
    )
    assert lifted.json()["batch"]["quality_status"] == "PENDING"  # must be re-released before use
    async with TestingSessionLocal() as s:
        inv = (
            await s.execute(select(Inventory).where(Inventory.id == stock.inventory_id))
        ).scalar_one()
        assert inv.quantity_quarantined == Decimal("0.0000")
        attempts = (
            (
                await s.execute(
                    select(AuditLedger.action).where(AuditLedger.entity_id == stock.batch_id)
                )
            )
            .scalars()
            .all()
        )
    assert {
        "UNAUTHORIZED_SIGNATURE_ATTEMPT",
        "BATCH_QUARANTINED",
        "BATCH_QUARANTINE_LIFTED",
    } <= set(attempts)


@pytest.mark.asyncio
async def test_recall_is_terminal_and_genealogy_traces_it(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    qa = await login(client, ctx["qa_email"], ctx["password"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    issued = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "10"), headers=staff
    )
    assert issued.status_code == 201

    recalled = await client.post(
        f"/batches/{stock.batch_id}/recall", json=_signed("RECALL", ctx["password"]), headers=qa
    )
    assert recalled.json()["batch"]["quality_status"] == "RECALLED"
    again = await client.post(
        f"/batches/{stock.batch_id}/quarantine",
        json=_signed("QUARANTINE_HOLD", ctx["password"]),
        headers=qa,
    )
    assert again.status_code == 409

    # Returns of a recalled batch are refused (must be destroyed, not restocked).
    ret = await client.post(
        "/stock-movements/return",
        json={
            "issue_movement_id": issued.json()["id"],
            "quantity": "2",
            "reason": "Unused at ward",
        },
        headers=staff,
    )
    assert ret.json()["error"]["code"] == "BATCH_RECALLED"

    genealogy = (await client.get(f"/batches/{stock.batch_id}/genealogy", headers=qa)).json()
    assert genealogy["batch"]["quality_status"] == "RECALLED"
    assert genealogy["movement_summary"]["ISSUE"] == "10.0000"
    assert {s["meaning"] for s in genealogy["signatures"]} == {"RECALL"}
    assert genealogy["current_locations"][0]["quantity_quarantined"] == "90.0000"


@pytest.mark.asyncio
async def test_return_and_signed_write_off(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("50"))
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])

    issued = (
        await client.post(
            "/stock-movements/issue", json=issue_payload(stock.inventory_id, "20"), headers=staff
        )
    ).json()
    too_many = await client.post(
        "/stock-movements/return",
        json={"issue_movement_id": issued["id"], "quantity": "21", "reason": "Unused at ward"},
        headers=staff,
    )
    assert too_many.json()["error"]["code"] == "RETURN_EXCEEDS_ISSUE"
    ret = await client.post(
        "/stock-movements/return",
        json={"issue_movement_id": issued["id"], "quantity": "5", "reason": "Unused at ward"},
        headers=staff,
    )
    assert ret.status_code == 201 and ret.json()["movement_type"] == "RETURN"

    no_perm = await client.post(
        "/stock-movements/write-off",
        json={
            "inventory_id": str(stock.inventory_id),
            "quantity": "3",
            "category": "DAMAGE",
            "reason": "Dropped tray",
            "reauth_password": ctx["password"],
        },
        headers=staff,
    )
    assert no_perm.status_code == 403
    written = await client.post(
        "/stock-movements/write-off",
        json={
            "inventory_id": str(stock.inventory_id),
            "quantity": "3",
            "category": "DAMAGE",
            "reason": "Dropped tray",
            "reauth_password": ctx["password"],
        },
        headers=manager,
    )
    assert written.status_code == 201, written.text
    assert written.json()["movement_type"] == "DAMAGE"

    inv = (await client.get(f"/inventory/{stock.inventory_id}", headers=manager)).json()
    assert inv["quantity_on_hand"] == "32.0000"  # 50 - 20 + 5 - 3
    assert inv["quantity_damaged"] == "3.0000"
    history = (
        await client.get(f"/inventory/{stock.inventory_id}/movements", headers=manager)
    ).json()
    assert {m["movement_type"] for m in history["items"]} == {"ISSUE", "RETURN", "DAMAGE"}

    summary = (await client.get("/inventory/summary", headers=manager)).json()
    assert Decimal(summary["total_units_on_hand"]) >= Decimal("32")
    filtered = (await client.get("/stock-movements?movement_type=return", headers=manager)).json()
    assert filtered["total"] == 1
