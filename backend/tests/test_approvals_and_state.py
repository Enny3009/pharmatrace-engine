from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.exceptions import InvalidStateTransition
from app.core.state_machine import STATE_MACHINES, assert_transition
from app.models.inventory import Inventory
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock, make_supplier


# ---------------------------------------------------------------- unit: state machine
def test_every_target_state_is_a_declared_state() -> None:
    for entity, machine in STATE_MACHINES.items():
        for state, targets in machine.items():
            assert targets <= set(machine), f"{entity}.{state} points to undeclared state"


@pytest.mark.parametrize(
    ("entity", "current", "target"),
    [
        ("PURCHASE_ORDER", "RECEIVED", "DRAFT"),
        ("PURCHASE_ORDER", "CANCELLED", "APPROVED"),
        ("BATCH", "RECALLED", "APPROVED"),
        ("STOCK_TRANSFER", "PENDING", "COMPLETED"),
        ("INVENTORY_ADJUSTMENT", "REJECTED", "COMPLETED"),
    ],
)
def test_illegal_transitions_are_rejected(entity: str, current: str, target: str) -> None:
    with pytest.raises(InvalidStateTransition) as exc:
        assert_transition(entity, current, target)
    assert exc.value.details["allowed_targets"] == sorted(STATE_MACHINES[entity][current])


@pytest.mark.asyncio
async def test_state_machines_are_published(client: AsyncClient) -> None:
    res = await client.get("/meta/state-machines")
    assert res.status_code == 200
    assert res.json()["PURCHASE_ORDER"]["DRAFT"] == ["CANCELLED", "PENDING_APPROVAL"]


# ---------------------------------------------------------------- purchase order lifecycle
@pytest.mark.asyncio
async def test_po_reject_cancel_and_illegal_moves(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    supplier = await make_supplier(ctx["organization_id"])
    admin = await login(client, ctx["admin_email"], ctx["password"])
    qa = await login(client, ctx["qa_email"], ctx["password"])

    async def new_po(number: str) -> str:
        res = await client.post(
            "/purchase-orders",
            json={
                "supplier_id": str(supplier),
                "po_number": number,
                "items": [
                    {
                        "product_id": str(stock.product_id),
                        "ordered_quantity": "10",
                        "unit_cost": "3.00",
                    }
                ],
            },
            headers=admin,
        )
        assert res.status_code == 201, res.text
        return res.json()["id"]

    po = await new_po("PO-SM-1")
    early = await client.post(f"/purchase-orders/{po}/approve", headers=qa)
    assert early.status_code == 409
    assert early.json()["error"]["details"]["allowed_targets"] == ["CANCELLED", "PENDING_APPROVAL"]

    await client.post(f"/purchase-orders/{po}/submit", headers=admin)
    rejected = await client.post(
        f"/purchase-orders/{po}/reject", json={"comments": "Wrong supplier pricing"}, headers=qa
    )
    assert rejected.json()["status"] == "REJECTED"
    cancel_rejected = await client.post(
        f"/purchase-orders/{po}/cancel", json={"reason": "obsolete"}, headers=admin
    )
    assert cancel_rejected.status_code == 409

    po2 = await new_po("PO-SM-2")
    await client.post(f"/purchase-orders/{po2}/submit", headers=admin)
    cancelled = await client.post(
        f"/purchase-orders/{po2}/cancel", json={"reason": "Budget freeze"}, headers=admin
    )
    assert cancelled.json()["status"] == "CANCELLED"
    approvals = (await client.get("/approvals?request_type=PURCHASE_ORDER", headers=admin)).json()[
        "items"
    ]
    withdrawn = next(a for a in approvals if a["reference_id"] == po2)
    assert withdrawn["status"] == "REJECTED"


# ---------------------------------------------------------------- unified approval workflow
@pytest.mark.asyncio
async def test_large_adjustment_flows_through_approval_queue(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("100.0000"))
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])

    # Small variance: applied immediately by the requester.
    small = await client.post(
        "/inventory/adjustments",
        json={
            "inventory_id": str(stock.inventory_id),
            "actual_quantity": "98",
            "reason": "Cycle count: 2 vials broken",
        },
        headers=staff,
    )
    assert small.json()["status"] == "COMPLETED"

    # Large variance: parked for a second person.
    large = await client.post(
        "/inventory/adjustments",
        json={
            "inventory_id": str(stock.inventory_id),
            "actual_quantity": "60",
            "reason": "Cycle count: pallet missing",
        },
        headers=staff,
    )
    assert large.json()["status"] == "PENDING"
    adj_id = large.json()["id"]

    async with TestingSessionLocal() as s:
        on_hand = (
            await s.execute(
                select(Inventory.quantity_on_hand).where(Inventory.id == stock.inventory_id)
            )
        ).scalar_one()
    assert on_hand == Decimal("98.0000")

    # Stock keeps moving while the adjustment waits for approval.
    issued = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "5"), headers=staff
    )
    assert issued.status_code == 201

    mine = (await client.get("/approvals/pending", headers=staff)).json()["items"]
    assert all(a["reference_id"] != adj_id for a in mine)  # never offered your own request
    queue = (await client.get("/approvals/pending", headers=manager)).json()["items"]
    request = next(a for a in queue if a["reference_id"] == adj_id)

    decided = await client.post(
        f"/approvals/{request['id']}/approve",
        json={"comments": "Verified with CCTV"},
        headers=manager,
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "APPROVED"

    adj = (await client.get(f"/inventory/adjustments/{adj_id}", headers=manager)).json()
    assert adj["status"] == "COMPLETED"
    async with TestingSessionLocal() as s:
        on_hand = (
            await s.execute(
                select(Inventory.quantity_on_hand).where(Inventory.id == stock.inventory_id)
            )
        ).scalar_one()
    # Counted 60 vs system 98 => delta -38, applied to the LIVE balance (98 - 5 issued = 93),
    # so the 5 units issued meanwhile are not silently overwritten: 93 - 38 = 55.
    assert on_hand == Decimal("55.0000")

    replay = await client.post(
        f"/approvals/{request['id']}/approve", json={"comments": "again"}, headers=manager
    )
    assert replay.status_code == 409


@pytest.mark.asyncio
async def test_rejected_transfer_via_approval_queue(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])

    transfer = await client.post(
        "/transfers",
        json={
            "product_id": str(stock.product_id),
            "batch_id": str(stock.batch_id),
            "source_location_id": str(stock.location_id),
            "destination_location_id": str(stock.second_location_id),
            "quantity": "5",
        },
        headers=staff,
    )
    tid = transfer.json()["id"]
    self_approve = await client.post(f"/transfers/{tid}/approve", headers=staff)
    assert self_approve.status_code == 403  # staff lacks inventory.transfer.approve

    queue = (await client.get("/approvals/pending", headers=manager)).json()["items"]
    req = next(a for a in queue if a["reference_id"] == tid)
    rej = await client.post(
        f"/approvals/{req['id']}/reject", json={"comments": "Destination is full"}, headers=manager
    )
    assert rej.json()["status"] == "REJECTED"
    assert (await client.get(f"/transfers/{tid}", headers=staff)).json()["status"] == "CANCELLED"


@pytest.mark.asyncio
async def test_approver_without_the_type_permission_gets_a_plain_refusal(
    client: AsyncClient, test_auth_context: dict
) -> None:
    """An inventory manager decides counts and transfers, not purchase orders."""
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    supplier = await make_supplier(ctx["organization_id"])
    admin = await login(client, ctx["admin_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])
    po = await client.post(
        "/purchase-orders",
        json={
            "supplier_id": str(supplier),
            "po_number": "PO-PERM-1",
            "items": [
                {"product_id": str(stock.product_id), "ordered_quantity": "5", "unit_cost": "2.00"}
            ],
        },
        headers=admin,
    )
    await client.post(f"/purchase-orders/{po.json()['id']}/submit", headers=admin)
    approvals = (await client.get("/approvals?request_type=PURCHASE_ORDER", headers=admin)).json()
    request = next(a for a in approvals["items"] if a["reference_id"] == po.json()["id"])

    refused = await client.post(
        f"/approvals/{request['id']}/approve", json={"comments": "Looks fine"}, headers=manager
    )
    assert refused.status_code == 403
    message = refused.json()["error"]["message"]
    assert message.startswith("Your role can't approve or reject purchase orders.")
    assert "purchase_order.approve" not in message
