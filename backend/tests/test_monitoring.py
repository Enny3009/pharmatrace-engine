"""Scheduled sweeps, run directly against the test database (no broker needed)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update

from app.models.audit import AuditLedger
from app.models.batch import Batch
from app.models.compliance import ComplianceIncident
from app.models.idempotency import IdempotencyKey
from app.models.outbox import OutboxEvent
from app.models.platform import DailyComplianceMetric
from app.models.product import Product
from app.models.temperature import TemperatureDevice, TemperatureExcursion
from app.services.audit_service import AuditService
from app.workers import monitoring_tasks as mt
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock


async def _events(org: uuid.UUID, event_type: str) -> list[OutboxEvent]:
    async with TestingSessionLocal() as s:
        return list(
            (
                await s.execute(
                    select(OutboxEvent).where(
                        OutboxEvent.organization_id == org, OutboxEvent.event_type == event_type
                    )
                )
            ).scalars()
        )


@pytest.mark.asyncio
async def test_expiry_sweep_blocks_expired_and_warns_by_tier(test_auth_context: dict) -> None:
    org = test_auth_context["organization_id"]
    soon = await make_stock(org, expiry_date=date.today() + timedelta(days=5))
    past = await make_stock(org, expiry_date=date.today() + timedelta(days=1))

    # Simulate tomorrow+1 for "past" by moving its expiry into the past.
    async with TestingSessionLocal() as s:
        await s.execute(
            update(Batch)
            .where(Batch.id == past.batch_id)
            .values(expiry_date=date.today() - timedelta(days=1))
        )
        await s.commit()

    result = await mt.sweep_expiring_batches_async(TestingSessionLocal)
    assert result["expired"] >= 1

    async with TestingSessionLocal() as s:
        expired = (await s.execute(select(Batch).where(Batch.id == past.batch_id))).scalar_one()
    assert expired.quality_status == "EXPIRED" and expired.quantity_quarantined == Decimal(
        "100.0000"
    )

    warnings = [
        e for e in await _events(org, "batch.expiry_warning") if e.aggregate_id == soon.batch_id
    ]
    assert warnings and warnings[0].payload["tier"] == 7
    assert [e for e in await _events(org, "batch.expired") if e.aggregate_id == past.batch_id]


@pytest.mark.asyncio
async def test_low_stock_detection(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("15"))
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "6"), headers=staff
    )  # 9 <= reorder 10

    await mt.check_low_stock_async(TestingSessionLocal)
    events = [
        e
        for e in await _events(ctx["organization_id"], "inventory.low_stock")
        if e.aggregate_id == stock.product_id
    ]
    assert events and events[0].payload["available"] == "9.0000"


@pytest.mark.asyncio
async def test_daily_chain_verification_opens_incident_on_tampering(
    test_auth_context: dict,
) -> None:
    org = test_auth_context["organization_id"]
    async with TestingSessionLocal() as s:
        entry = await AuditService.append_audit_entry(
            s,
            org,
            test_auth_context["admin_id"],
            "TEST_ACTION",
            "BATCH",
            uuid.uuid4(),
            None,
            {"qty": 1},
        )
        await s.commit()
        await s.execute(
            text("UPDATE audit_ledger SET new_values = '{\"qty\": 999}' WHERE id = :id"),
            {"id": entry.id},
        )
        await s.commit()

    results = await mt.verify_audit_hash_chains_async(TestingSessionLocal)
    assert results[str(org)] is False
    async with TestingSessionLocal() as s:
        incident = (
            await s.execute(
                select(ComplianceIncident).where(
                    ComplianceIncident.organization_id == org,
                    ComplianceIncident.incident_type == "DATA_INTEGRITY",
                )
            )
        ).scalar_one()
    assert incident.severity == "CRITICAL"
    assert await _events(org, "compliance.audit_chain_broken")

    # Re-running does not open a second incident.
    await mt.verify_audit_hash_chains_async(TestingSessionLocal)
    async with TestingSessionLocal() as s:
        count = len(
            (
                await s.execute(
                    select(ComplianceIncident).where(
                        ComplianceIncident.organization_id == org,
                        ComplianceIncident.incident_type == "DATA_INTEGRITY",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert count == 1


@pytest.mark.asyncio
async def test_silent_sensor_excursion_still_quarantines_and_offline_devices_flagged(
    test_auth_context: dict,
) -> None:
    org = test_auth_context["organization_id"]
    stock = await make_stock(org)
    async with TestingSessionLocal() as s:
        s.add(
            TemperatureExcursion(
                organization_id=org,
                storage_location_id=stock.location_id,
                observed_temperature=Decimal("9.10"),
                allowed_minimum=Decimal("2.00"),
                allowed_maximum=Decimal("8.00"),
                started_at=datetime.now(UTC) - timedelta(minutes=20),
                severity="HIGH",
                status="OPEN",
            )
        )
        s.add(
            TemperatureDevice(
                organization_id=org,
                storage_location_id=stock.location_id,
                device_identifier=f"SILENT-{uuid.uuid4().hex[:6]}",
                api_key_hash="x" * 64,
                min_temperature=Decimal("2"),
                max_temperature=Decimal("8"),
                status="ACTIVE",
                last_seen_at=datetime.now(UTC) - timedelta(hours=2),
            )
        )
        await s.commit()

    result = await mt.check_temperature_excursions_async(TestingSessionLocal)
    assert result["batches_quarantined"] >= 1 and result["devices_offline"] >= 1
    async with TestingSessionLocal() as s:
        batch = (await s.execute(select(Batch).where(Batch.id == stock.batch_id))).scalar_one()
    assert batch.quality_status == "QUARANTINED"
    assert await _events(org, "temperature.device_offline")


@pytest.mark.asyncio
async def test_metrics_aggregation_and_housekeeping(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "1"), headers=staff
    )

    assert await mt.aggregate_compliance_metrics_async(date.today(), TestingSessionLocal) >= 1
    assert (
        await mt.aggregate_compliance_metrics_async(date.today(), TestingSessionLocal) >= 1
    )  # upsert, no duplicate
    async with TestingSessionLocal() as s:
        rows = (
            (
                await s.execute(
                    select(DailyComplianceMetric).where(
                        DailyComplianceMetric.organization_id == ctx["organization_id"],
                        DailyComplianceMetric.metric_date == date.today(),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1 and rows[0].stock_movements >= 1

        s.add(
            IdempotencyKey(
                organization_id=ctx["organization_id"],
                idempotency_key="old-key",
                request_method="POST",
                request_path="/x",
                request_hash="h",
                response_status=200,
                response_body={},
                expires_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        await s.commit()
    assert await mt.cleanup_expired_idempotency_keys_async(TestingSessionLocal) >= 1
    _ = Product, AuditLedger  # imported for clarity of the scenario
