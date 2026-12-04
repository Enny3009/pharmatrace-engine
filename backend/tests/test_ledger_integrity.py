"""
Every inventory mutation must produce stock movement + hash-chained audit row + outbox event
in ONE transaction - and a failed mutation must leave no trace at all.
"""

import asyncio
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.models.audit import AuditLedger
from app.models.inventory import Inventory, StockMovement
from app.models.outbox import OutboxEvent
from app.services.audit_service import AuditService
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock


async def _counts(org_id) -> tuple[int, int, int]:  # noqa: ANN001
    async with TestingSessionLocal() as s:
        moves = (
            await s.execute(
                select(func.count())
                .select_from(StockMovement)
                .where(StockMovement.organization_id == org_id)
            )
        ).scalar_one()
        audits = (
            await s.execute(
                select(func.count())
                .select_from(AuditLedger)
                .where(AuditLedger.organization_id == org_id)
            )
        ).scalar_one()
        events = (
            await s.execute(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.organization_id == org_id)
            )
        ).scalar_one()
    return moves, audits, events


@pytest.mark.asyncio
async def test_stock_issue_writes_movement_audit_and_outbox_atomically(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = await login(client, ctx["warehouse_email"], ctx["password"])
    headers["X-Request-ID"] = "req-ledger-test-001"

    res = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "25"), headers=headers
    )
    assert res.status_code == 201, res.text
    assert res.headers["X-Request-ID"] == "req-ledger-test-001"

    async with TestingSessionLocal() as s:
        inv = (
            await s.execute(select(Inventory).where(Inventory.id == stock.inventory_id))
        ).scalar_one()
        assert inv.quantity_on_hand == Decimal("75.0000")
        assert inv.version == 2

        audit = (
            await s.execute(
                select(AuditLedger).where(
                    AuditLedger.organization_id == ctx["organization_id"],
                    AuditLedger.action == "STOCK_ISSUED",
                )
            )
        ).scalar_one()
        assert audit.entity_id == stock.inventory_id
        assert audit.request_id == "req-ledger-test-001"
        assert audit.old_values["quantity_on_hand"] == "100.0000"
        assert audit.new_values["quantity_on_hand"] == "75.0000"

        event = (
            await s.execute(
                select(OutboxEvent).where(
                    OutboxEvent.organization_id == ctx["organization_id"],
                    OutboxEvent.event_type == "inventory.issued",
                )
            )
        ).scalar_one()
        assert event.status == "PENDING"
        assert event.payload["quantity"] == "25"
        assert event.payload["request_id"] == "req-ledger-test-001"

        report = await AuditService.verify_chain_integrity(s, ctx["organization_id"])
        assert report["verified"] is True


@pytest.mark.asyncio
async def test_rejected_issue_leaves_no_partial_writes(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("5.0000"))
    headers = await login(client, ctx["warehouse_email"], ctx["password"])

    before = await _counts(ctx["organization_id"])
    res = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "6"), headers=headers
    )

    assert res.status_code == 422
    body = res.json()["error"]
    assert body["code"] == "INVENTORY_INSUFFICIENT"
    assert body["details"] == {"requested": "6", "available": "5.0000"}
    assert body["request_id"]
    assert await _counts(ctx["organization_id"]) == before


@pytest.mark.asyncio
async def test_stale_expected_version_is_rejected_with_409(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = await login(client, ctx["warehouse_email"], ctx["password"])

    first = await client.post(
        "/stock-movements/issue",
        json=issue_payload(stock.inventory_id, "1", expected_version=1),
        headers=headers,
    )
    assert first.status_code == 201

    stale = await client.post(
        "/stock-movements/issue",
        json=issue_payload(stock.inventory_id, "1", expected_version=1),
        headers=headers,
    )
    assert stale.status_code == 409
    err = stale.json()["error"]
    assert err["code"] == "CONCURRENCY_CONFLICT"
    assert err["details"] == {"expected_version": 1, "current_version": 2}


@pytest.mark.asyncio
async def test_ten_workers_twenty_units_from_eighty(
    client: AsyncClient, test_auth_context: dict
) -> None:
    """Spec scenario: 10 concurrent requests x 20 units against 80 available -> exactly 4 succeed."""
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("80.0000"))
    headers = await login(client, ctx["warehouse_email"], ctx["password"])

    responses = await asyncio.gather(
        *[
            client.post(
                "/stock-movements/issue",
                json=issue_payload(stock.inventory_id, "20"),
                headers=headers,
            )
            for _ in range(10)
        ]
    )
    codes = sorted(r.status_code for r in responses)
    assert codes.count(201) == 4, codes
    assert all(c in (409, 422) for c in codes if c != 201), codes

    async with TestingSessionLocal() as s:
        inv = (
            await s.execute(select(Inventory).where(Inventory.id == stock.inventory_id))
        ).scalar_one()
        assert inv.quantity_available == Decimal("0.0000")
        assert inv.quantity_on_hand == Decimal("0.0000")
        issued_audits = (
            await s.execute(
                select(func.count())
                .select_from(AuditLedger)
                .where(
                    AuditLedger.organization_id == ctx["organization_id"],
                    AuditLedger.action == "STOCK_ISSUED",
                )
            )
        ).scalar_one()
        assert issued_audits == 4
        assert (await AuditService.verify_chain_integrity(s, ctx["organization_id"]))[
            "verified"
        ] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("quality", "release", "code"),
    [
        ("QUARANTINED", "UNRELEASED", "BATCH_QUARANTINED"),
        ("RECALLED", "UNRELEASED", "BATCH_RECALLED"),
        ("PENDING", "UNRELEASED", "BATCH_NOT_RELEASED"),
    ],
)
async def test_non_issuable_batches_are_blocked(
    client: AsyncClient, test_auth_context: dict, quality: str, release: str, code: str
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quality_status=quality, release_status=release)
    headers = await login(client, ctx["warehouse_email"], ctx["password"])

    issue = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id), headers=headers
    )
    assert issue.status_code == 409
    assert issue.json()["error"]["code"] == code

    transfer = await client.post(
        "/transfers",
        json={
            "product_id": str(stock.product_id),
            "batch_id": str(stock.batch_id),
            "source_location_id": str(stock.location_id),
            "destination_location_id": str(stock.second_location_id),
            "quantity": "1",
        },
        headers=headers,
    )
    assert transfer.status_code == 409
    assert transfer.json()["error"]["code"] == code


@pytest.mark.asyncio
async def test_transfer_writes_two_legs_audit_and_event(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = await login(client, ctx["warehouse_email"], ctx["password"])

    created = await client.post(
        "/transfers",
        json={
            "product_id": str(stock.product_id),
            "batch_id": str(stock.batch_id),
            "source_location_id": str(stock.location_id),
            "destination_location_id": str(stock.second_location_id),
            "quantity": "30",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    manager = await login(client, ctx["manager_email"], ctx["password"])
    approved = await client.post(f"/transfers/{created.json()['id']}/approve", headers=manager)
    assert approved.status_code == 200, approved.text
    done = await client.post(f"/transfers/{created.json()['id']}/complete", headers=headers)
    assert done.status_code == 200, done.text

    async with TestingSessionLocal() as s:
        legs = (
            (
                await s.execute(
                    select(StockMovement.quantity).where(
                        StockMovement.reference_id == done.json()["id"]
                    )
                )
            )
            .scalars()
            .all()
        )
        assert sorted(legs) == [Decimal("-30.0000"), Decimal("30.0000")]
        events = (
            (
                await s.execute(
                    select(OutboxEvent.event_type).where(
                        OutboxEvent.aggregate_id == done.json()["id"]
                    )
                )
            )
            .scalars()
            .all()
        )
        assert set(events) == {
            "inventory.transfer_requested",
            "inventory.transfer_approved",
            "inventory.transferred",
        }
