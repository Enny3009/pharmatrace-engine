import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from tests.conftest import login
from tests.factories import make_stock


@pytest.mark.asyncio
async def test_device_ingest_excursion_investigation_lifecycle(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    qa = await login(client, ctx["qa_email"], ctx["password"])
    compliance_lead = await login(client, ctx["admin_email"], ctx["password"])

    device = await client.post(
        "/temperature/devices",
        json={
            "storage_location_id": str(stock.location_id),
            "device_identifier": f"SENSOR-{uuid.uuid4().hex[:6]}",
            "min_temperature": "2.00",
            "max_temperature": "8.00",
        },
        headers=staff,
    )
    assert device.status_code == 201, device.text
    secret = device.json()["api_key"]
    assert secret.startswith("ptd_")
    listed = (await client.get(f"/temperature/devices/{device.json()['id']}", headers=staff)).json()
    assert "api_key" not in listed  # never shown again

    ident = device.json()["device_identifier"]
    bad = await client.post(
        "/temperature/ingest",
        json={"device_identifier": ident, "temperature": "5"},
        headers={"X-Device-API-Key": "wrong"},
    )
    assert bad.status_code == 401

    t0 = datetime.now(UTC) - timedelta(minutes=30)
    spike = await client.post(
        "/temperature/ingest",
        json={
            "device_identifier": ident,
            "temperature": "57.2",
            "unit": "F",
            "timestamp": t0.isoformat(),
        },  # 14 °C
        headers={"X-Device-API-Key": secret},
    )
    assert spike.json()["status"] == "EXCURSION"
    assert spike.json()["temperature"] == "14.00"

    excursions = (await client.get("/temperature/excursions?status=OPEN", headers=qa)).json()[
        "items"
    ]
    exc = next(e for e in excursions if e["storage_location_id"] == str(stock.location_id))
    assert exc["severity"] == "CRITICAL"
    batch = (await client.get(f"/batches/{stock.batch_id}", headers=qa)).json()
    assert batch["quality_status"] == "QUARANTINED"

    await client.post(
        f"/temperature/excursions/{exc['id']}/investigate",
        json={"notes": "Door alarm log pulled"},
        headers=qa,
    )
    # The dashboard counts OPEN and INVESTIGATING together; the list filter must match it.
    still_open = (
        await client.get("/temperature/excursions?status=OPEN,INVESTIGATING", headers=qa)
    ).json()["items"]
    assert exc["id"] in {e["id"] for e in still_open}
    assert {e["status"] for e in still_open} <= {"OPEN", "INVESTIGATING"}
    ongoing = await client.post(
        f"/temperature/excursions/{exc['id']}/resolve",
        json={"resolution": "Door seal replaced", "product_impact": "QUARANTINE_MAINTAINED"},
        headers=qa,
    )
    assert ongoing.json()["error"]["code"] == "EXCURSION_ONGOING"

    normal = await client.post(
        "/temperature/records",
        json={
            "storage_location_id": str(stock.location_id),
            "temperature": "5.1",
            "recorded_at": (t0 + timedelta(minutes=20)).isoformat(),
        },
        headers=staff,
    )
    assert normal.json()["source"] == "MANUAL" and normal.json()["status"] == "NORMAL"

    resolved = await client.post(
        f"/temperature/excursions/{exc['id']}/resolve",
        json={"resolution": "Door seal replaced", "product_impact": "QUARANTINE_MAINTAINED"},
        headers=qa,
    )
    assert resolved.json()["status"] == "RESOLVED"
    assert resolved.json()["duration_seconds"] == 1200
    records = (await client.get(f"/temperature/excursions/{exc['id']}/records", headers=qa)).json()
    assert len(records) == 2

    self_close = await client.post(f"/temperature/excursions/{exc['id']}/close", headers=qa)
    assert self_close.json()["error"]["code"] == "CANNOT_APPROVE_OWN_WORK"
    closed = await client.post(
        f"/temperature/excursions/{exc['id']}/close", headers=compliance_lead
    )
    assert closed.json()["status"] == "CLOSED"


@pytest.mark.asyncio
async def test_compliance_incident_and_rules(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    qa = await login(client, ctx["qa_email"], ctx["password"])
    admin = await login(client, ctx["admin_email"], ctx["password"])

    incident = await client.post(
        "/compliance/incidents",
        json={
            "incident_type": "INVENTORY_MISMATCH",
            "severity": "MEDIUM",
            "reference_type": "inventory",
            "reference_id": str(uuid.uuid4()),
            "description": "Cycle count variance of 12 units in cold room 1",
        },
        headers=qa,
    )
    assert incident.status_code == 201 and incident.json()["status"] == "OPEN"
    iid = incident.json()["id"]

    assigned = await client.post(
        f"/compliance/incidents/{iid}/assign",
        json={"assigned_to": str(ctx["qa_id"])},
        headers=admin,
    )
    assert assigned.json()["status"] == "ASSIGNED"
    open_or_assigned = (
        await client.get("/compliance/incidents?status=OPEN,ASSIGNED", headers=admin)
    ).json()["items"]
    assert iid in {i["id"] for i in open_or_assigned}
    assert {i["status"] for i in open_or_assigned} <= {"OPEN", "ASSIGNED"}
    resolved = await client.post(
        f"/compliance/incidents/{iid}/resolve",
        json={"resolution_notes": "Mis-pick corrected"},
        headers=qa,
    )
    assert resolved.json()["status"] == "RESOLVED"
    assert (await client.post(f"/compliance/incidents/{iid}/close", headers=qa)).status_code == 403
    assert (await client.post(f"/compliance/incidents/{iid}/close", headers=admin)).json()[
        "status"
    ] == "CLOSED"
    frozen = await client.patch(
        f"/compliance/incidents/{iid}", json={"severity": "LOW"}, headers=admin
    )
    assert frozen.json()["error"]["code"] == "INCIDENT_CLOSED"

    rule = await client.post(
        "/compliance/rules",
        json={
            "name": "Expiry 30d",
            "rule_type": "EXPIRY_WINDOW",
            "configuration": {"days_before_expiry": 30},
        },
        headers=admin,
    )
    assert rule.status_code == 201
    rid = rule.json()["id"]
    assert (await client.post(f"/compliance/rules/{rid}/disable", headers=admin)).json()[
        "enabled"
    ] is False
    assert (await client.delete(f"/compliance/rules/{rid}", headers=admin)).json()["error"][
        "code"
    ] == "NO_CHANGE"
    assert (await client.post(f"/compliance/rules/{rid}/enable", headers=admin)).json()[
        "enabled"
    ] is True
