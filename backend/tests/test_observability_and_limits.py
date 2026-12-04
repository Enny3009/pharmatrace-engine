from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.config import settings
from tests.conftest import login
from tests.factories import issue_payload, make_stock


def _metric(body: str, name: str, **labels: str) -> float:
    for line in body.splitlines():
        if line.startswith(name) and all(f'{k}="{v}"' in line for k, v in labels.items()):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


@pytest.mark.asyncio
async def test_metrics_count_only_committed_business_events(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"], quantity=Decimal("5"))
    staff = await login(client, ctx["warehouse_email"], ctx["password"])

    async def issued() -> float:
        body = (await client.get("http://testserver/metrics")).text
        return _metric(body, "domain_events_total", event_type="inventory.issued")

    before = await issued()
    assert (
        await client.post(
            "/stock-movements/issue", json=issue_payload(stock.inventory_id, "9"), headers=staff
        )
    ).status_code == 422
    assert await issued() == before  # rolled back -> not counted
    assert (
        await client.post(
            "/stock-movements/issue", json=issue_payload(stock.inventory_id, "2"), headers=staff
        )
    ).status_code == 201
    assert await issued() == before + 1

    await client.get(f"/inventory/{stock.inventory_id}", headers=staff)
    body = (await client.get("http://testserver/metrics")).text
    # Labels use the route template, never the raw path with IDs (bounded cardinality).
    assert 'route="/api/v1/stock-movements/issue"' in body
    assert 'route="/api/v1/inventory/{inventory_id}"' in body
    assert str(stock.inventory_id) not in body


@pytest.mark.asyncio
async def test_login_rate_limit(
    client: AsyncClient, test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH", "3/60")
    ctx = test_auth_context
    creds = {"email": ctx["admin_email"], "password": "wrong-password"}
    codes = []
    for _ in range(4):
        res = await client.post("/auth/login", json=creds, headers={"X-Forwarded-For": "ignored"})
        codes.append(res.status_code)
    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429
    assert res.json()["error"]["code"] == "RATE_LIMITED"
    assert int(res.headers["retry-after"]) >= 1


@pytest.mark.asyncio
async def test_rate_limit_headers_on_api_calls(
    client: AsyncClient, test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_DEFAULT", "1000/60")
    ctx = test_auth_context
    admin = await login(client, ctx["admin_email"], ctx["password"])
    res = await client.get("/products", headers=admin)
    assert res.headers["x-ratelimit-limit"] == "1000"
    assert int(res.headers["x-ratelimit-remaining"]) <= 999
