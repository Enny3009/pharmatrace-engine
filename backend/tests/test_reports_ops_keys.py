import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from app.models.outbox import OutboxEvent
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "inventory",
        "stock-movements",
        "expiry",
        "temperature",
        "compliance",
        "purchase-orders",
        "suppliers",
        "warehouses",
        "summary",
    ],
)
async def test_every_report_renders(
    client: AsyncClient, test_auth_context: dict, path: str
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "5"), headers=staff
    )
    admin = await login(client, ctx["admin_email"], ctx["password"])
    res = await client.get(f"/reports/{path}", headers=admin)
    assert res.status_code == 200, res.text
    if path == "inventory":
        assert res.json()["rows"][0]["quantity_on_hand"] == "95.0000"


@pytest.mark.asyncio
async def test_export_job_lifecycle(client: AsyncClient, test_auth_context: dict) -> None:
    from app.core.storage import get_minio_client
    from app.workers.report_tasks import _generate

    try:
        get_minio_client().list_buckets()
    except Exception:  # noqa: BLE001
        pytest.skip("MinIO not reachable")

    ctx = test_auth_context
    await make_stock(ctx["organization_id"])
    admin = await login(client, ctx["admin_email"], ctx["password"])
    job = await client.post("/reports/inventory/export", json={"format": "XLSX"}, headers=admin)
    assert job.status_code == 202 and job.json()["status"] == "PENDING"

    status = await _generate(uuid.UUID(job.json()["id"]), TestingSessionLocal)
    assert status == "COMPLETED"
    done = (await client.get(f"/reports/exports/{job.json()['id']}", headers=admin)).json()
    assert done["row_count"] == 1 and done["download_url"]
    file = await client.get(f"/reports/exports/{job.json()['id']}/download", headers=admin)
    assert file.status_code == 200 and file.content[:2] == b"PK"  # XLSX is a zip container


@pytest.mark.asyncio
async def test_dead_letter_replay(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "1"), headers=staff
    )
    async with TestingSessionLocal() as s:
        await s.execute(
            update(OutboxEvent)
            .where(OutboxEvent.organization_id == ctx["organization_id"])
            .values(status="FAILED", attempts=8, last_error="simulated broker outage")
        )
        await s.commit()

    admin = await login(client, ctx["admin_email"], ctx["password"])
    dlq = (await client.get("/ops/dlq", headers=admin)).json()
    assert dlq["total"] >= 1 and dlq["items"][0]["last_error"] == "simulated broker outage"
    replayed = await client.post(f"/ops/dlq/{dlq['items'][0]['id']}/replay", headers=admin)
    assert replayed.json()["status"] == "PENDING" and replayed.json()["attempts"] == 0
    stats = (await client.get("/ops/outbox/stats", headers=admin)).json()
    assert stats["by_status"]["PENDING"] >= 1


@pytest.mark.asyncio
async def test_api_key_scoping_and_revocation(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    await make_stock(ctx["organization_id"])
    admin = await login(client, ctx["admin_email"], ctx["password"])

    created = await client.post(
        "/api-keys",
        json={"name": "ERP read-only sync", "permissions": ["product.read", "inventory.read"]},
        headers=admin,
    )
    assert created.status_code == 201
    raw = created.json()["api_key"]
    machine = {"X-API-Key": raw}

    assert (await client.get("/products", headers=machine)).status_code == 200
    denied = await client.post(
        "/products",
        json={
            "sku": "X-1",
            "name": "X",
            "dosage_form": "VIAL",
            "storage_type": "AMBIENT_15_25C",
            "min_temperature": "15",
            "max_temperature": "25",
            "reorder_level": "1",
        },
        headers=machine,
    )
    assert denied.status_code == 403
    listing = (await client.get("/api-keys", headers=admin)).json()
    assert listing[0]["last_used_at"] is not None and "api_key" not in listing[0]

    await client.delete(f"/api-keys/{created.json()['id']}", headers=admin)
    assert (await client.get("/products", headers=machine)).status_code == 401
