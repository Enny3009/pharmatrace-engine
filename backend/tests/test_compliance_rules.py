"""Compliance rules drive the real checks: changing or switching off a rule changes behaviour."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.models.batch import Batch
from app.models.inventory import Inventory
from app.models.outbox import OutboxEvent
from app.models.temperature import TemperatureDevice
from app.services.excursion_service import ExcursionService
from app.workers import monitoring_tasks as mt
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock


async def _rule(client: AsyncClient, headers: dict, rule_type: str, config: dict, **extra) -> dict:
    res = await client.post(
        "/compliance/rules",
        json={
            "name": f"{rule_type} {uuid.uuid4().hex[:6]}",
            "rule_type": rule_type,
            "configuration": config,
            **extra,
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


async def _events(org: uuid.UUID, event_type: str, aggregate_id: uuid.UUID) -> list[OutboxEvent]:
    async with TestingSessionLocal() as s:
        return list(
            (
                await s.execute(
                    select(OutboxEvent).where(
                        OutboxEvent.organization_id == org,
                        OutboxEvent.event_type == event_type,
                        OutboxEvent.aggregate_id == aggregate_id,
                    )
                )
            ).scalars()
        )


def _adjust(stock, quantity: str) -> dict:  # noqa: ANN001
    return {
        "inventory_id": str(stock.inventory_id),
        "actual_quantity": quantity,
        "reason": "Cycle count correction",
    }


@pytest.mark.asyncio
async def test_rule_settings_are_validated_and_single_per_type(
    client: AsyncClient, test_auth_context: dict
) -> None:
    admin = await login(client, test_auth_context["admin_email"], test_auth_context["password"])

    bad = await client.post(
        "/compliance/rules",
        json={
            "name": "Broken",
            "rule_type": "TEMPERATURE_THRESHOLD",
            "configuration": {"tolerance_minutes": 0},
        },
        headers=admin,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_RULE_CONFIG"
    unknown = await client.post(
        "/compliance/rules",
        json={"name": "Odd", "rule_type": "LOW_STOCK", "configuration": {"colour": "red"}},
        headers=admin,
    )
    assert unknown.json()["error"]["code"] == "INVALID_RULE_CONFIG"

    first = await _rule(client, admin, "EXPIRY_WINDOW", {"warning_days": [30]})
    second = await client.post(
        "/compliance/rules",
        json={
            "name": "Second",
            "rule_type": "EXPIRY_WINDOW",
            "configuration": {"warning_days": [9]},
        },
        headers=admin,
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "RULE_TYPE_ACTIVE"

    # A second rule can be kept switched off and only turned on once the first is off.
    spare = await _rule(client, admin, "EXPIRY_WINDOW", {"warning_days": [9]}, enabled=False)
    blocked = await client.post(f"/compliance/rules/{spare['id']}/enable", headers=admin)
    assert blocked.json()["error"]["code"] == "RULE_TYPE_ACTIVE"
    await client.post(f"/compliance/rules/{first['id']}/disable", headers=admin)
    assert (await client.post(f"/compliance/rules/{spare['id']}/enable", headers=admin)).json()[
        "enabled"
    ] is True

    patched = await client.patch(
        f"/compliance/rules/{spare['id']}",
        json={"configuration": {"warning_days": [10, 45, 10]}},
        headers=admin,
    )
    assert patched.json()["error"]["code"] == "INVALID_RULE_CONFIG"


@pytest.mark.asyncio
async def test_supplier_verification_cannot_be_switched_off(
    client: AsyncClient, test_auth_context: dict
) -> None:
    admin = await login(client, test_auth_context["admin_email"], test_auth_context["password"])
    rule = await _rule(client, admin, "SUPPLIER_VERIFICATION", {"require_status": "APPROVED"})
    for path in (f"/compliance/rules/{rule['id']}/disable", f"/compliance/rules/{rule['id']}"):
        method = client.delete if path.endswith(rule["id"]) else client.post
        res = await method(path, headers=admin)
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "RULE_REQUIRED"


@pytest.mark.asyncio
async def test_adjustment_limit_comes_from_the_rule(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])

    # Built-in limit (no rule): a 20-unit difference needs approval.
    res = await client.post("/inventory/adjustments", json=_adjust(stock, "80"), headers=staff)
    assert res.json()["status"] == "PENDING"
    await client.post(f"/inventory/adjustments/{res.json()['id']}/reject", headers=admin)

    rule = await _rule(client, admin, "ADJUSTMENT_LIMIT", {"max_units_without_approval": 25})
    res = await client.post("/inventory/adjustments", json=_adjust(stock, "80"), headers=staff)
    assert res.json()["status"] == "COMPLETED"

    # Tightened: 80 -> 77 is now over the limit.
    await client.patch(
        f"/compliance/rules/{rule['id']}",
        json={"configuration": {"max_units_without_approval": 2}},
        headers=admin,
    )
    res = await client.post("/inventory/adjustments", json=_adjust(stock, "77"), headers=staff)
    assert res.json()["status"] == "PENDING"


@pytest.mark.asyncio
async def test_transfer_block_follows_the_rule_and_held_stock_stays_held(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"], quality_status="QUARANTINED")
    async with TestingSessionLocal() as s:
        await s.execute(
            update(Inventory)
            .where(Inventory.id == stock.inventory_id)
            .values(quantity_quarantined=Decimal("100"))
        )
        await s.commit()
    body = {
        "product_id": str(stock.product_id),
        "batch_id": str(stock.batch_id),
        "source_location_id": str(stock.location_id),
        "destination_location_id": str(stock.second_location_id),
        "quantity": "40",
    }

    # Default (no rule): quarantined stock cannot be moved.
    refused = await client.post("/transfers", json=body, headers=staff)
    assert refused.json()["error"]["code"] == "BATCH_QUARANTINED"

    # A rule that only blocks recalled stock lets quarantined stock move to a quarantine cage.
    await _rule(client, admin, "QUARANTINE_TRANSFER_BLOCK", {"statuses": ["RECALLED"]})
    created = await client.post("/transfers", json=body, headers=staff)
    assert created.status_code == 201, created.text
    tid = created.json()["id"]
    assert (
        await client.post(f"/transfers/{tid}/approve", json={}, headers=manager)
    ).status_code == 200
    assert (await client.post(f"/transfers/{tid}/start", headers=staff)).status_code == 200
    done = await client.post(f"/transfers/{tid}/complete", headers=staff)
    assert done.json()["status"] == "COMPLETED", done.text

    async with TestingSessionLocal() as s:
        rows = {
            r.storage_location_id: r
            for r in (
                await s.execute(select(Inventory).where(Inventory.batch_id == stock.batch_id))
            ).scalars()
        }
    assert rows[stock.location_id].quantity_quarantined == Decimal("60")
    assert rows[stock.second_location_id].quantity_quarantined == Decimal("40")

    # Moving it never makes it usable.
    dest = rows[stock.second_location_id]
    issue = await client.post(
        "/stock-movements/issue", json=issue_payload(dest.id, "1"), headers=staff
    )
    assert issue.json()["error"]["code"] == "BATCH_QUARANTINED"


@pytest.mark.asyncio
async def test_switching_off_alert_rules_stops_the_alerts(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    admin = await login(client, ctx["admin_email"], ctx["password"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])

    low = await make_stock(org, quantity=Decimal("15"))
    await client.post(
        "/stock-movements/issue", json=issue_payload(low.inventory_id, "6"), headers=staff
    )
    rule = await _rule(
        client, admin, "LOW_STOCK", {"use_product_reorder_level": True}, severity="HIGH"
    )
    await mt.check_low_stock_async(TestingSessionLocal)
    events = await _events(org, "inventory.low_stock", low.product_id)
    assert events and events[0].payload["severity"] == "HIGH"

    await client.post(f"/compliance/rules/{rule['id']}/disable", headers=admin)
    async with TestingSessionLocal() as s:
        await s.execute(
            update(OutboxEvent)
            .where(OutboxEvent.organization_id == org)
            .values(event_type="seen.low_stock")
        )
        await s.commit()
    await mt.check_low_stock_async(TestingSessionLocal)
    assert not await _events(org, "inventory.low_stock", low.product_id)

    # Expiry window: only the configured days warn.
    in_20 = await make_stock(org, expiry_date=date.today() + timedelta(days=20))
    expiry = await _rule(client, admin, "EXPIRY_WINDOW", {"warning_days": [10]})
    await mt.sweep_expiring_batches_async(TestingSessionLocal)
    assert not await _events(org, "batch.expiry_warning", in_20.batch_id)
    await client.patch(
        f"/compliance/rules/{expiry['id']}",
        json={"configuration": {"warning_days": [30, 10]}},
        headers=admin,
    )
    await mt.sweep_expiring_batches_async(TestingSessionLocal)
    warned = await _events(org, "batch.expiry_warning", in_20.batch_id)
    assert warned and warned[0].payload["tier"] == 30


@pytest.mark.asyncio
async def test_cold_chain_limits_come_from_the_rule(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    org = ctx["organization_id"]
    admin = await login(client, ctx["admin_email"], ctx["password"])

    async def reading_at(temperature: float) -> str:
        stock = await make_stock(org)
        key = f"key-{uuid.uuid4().hex}"
        ident = f"DEV-{uuid.uuid4().hex[:8]}"
        async with TestingSessionLocal() as s:
            s.add(
                TemperatureDevice(
                    organization_id=org,
                    storage_location_id=stock.location_id,
                    device_identifier=ident,
                    api_key_hash=ExcursionService.hash_api_key(key),
                    min_temperature=Decimal("2.00"),
                    max_temperature=Decimal("8.00"),
                )
            )
            await s.commit()
        res = await client.post(
            "/temperature/ingest",
            json={"device_identifier": ident, "api_key": key, "temperature": temperature},
        )
        assert res.status_code == 200, res.text
        async with TestingSessionLocal() as s:
            return (
                await s.execute(select(Batch.quality_status).where(Batch.id == stock.batch_id))
            ).scalar_one()

    # 1.5 °C over the range: below the built-in 5 °C margin, so no immediate quarantine.
    assert await reading_at(9.5) == "APPROVED"
    await _rule(
        client, admin, "TEMPERATURE_THRESHOLD", {"tolerance_minutes": 15, "critical_delta_c": 1}
    )
    assert await reading_at(9.5) == "QUARANTINED"


@pytest.mark.asyncio
async def test_out_of_date_count_is_refused_with_a_clear_message(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    manager = await login(client, ctx["manager_email"], ctx["password"])
    stock = await make_stock(ctx["organization_id"])

    # Counted 20 of 100 (pending), then another count sets the shelf to 95 and one to 15.
    stale = await client.post("/inventory/adjustments", json=_adjust(stock, "20"), headers=staff)
    assert stale.json()["status"] == "PENDING"
    await client.post("/inventory/adjustments", json=_adjust(stock, "95"), headers=staff)
    fresh = await client.post("/inventory/adjustments", json=_adjust(stock, "15"), headers=staff)
    await client.post(
        f"/inventory/adjustments/{fresh.json()['id']}/approve",
        json={"comments": "Recounted"},
        headers=manager,
    )

    res = await client.post(
        f"/inventory/adjustments/{stale.json()['id']}/approve",
        json={"comments": "ok"},
        headers=manager,
    )
    error = res.json()["error"]
    assert error["code"] == "STALE_COUNT"
    assert "out of date" in error["message"] and "100" in error["message"]
    assert "Reject it and record a new count" in error["message"]
