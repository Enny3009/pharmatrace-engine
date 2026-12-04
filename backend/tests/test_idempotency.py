import asyncio
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.models.inventory import Inventory, StockMovement
from tests.conftest import TestingSessionLocal, login
from tests.factories import issue_payload, make_stock


async def _on_hand(inventory_id) -> Decimal:  # noqa: ANN001
    async with TestingSessionLocal() as s:
        return (
            await s.execute(select(Inventory.quantity_on_hand).where(Inventory.id == inventory_id))
        ).scalar_one()


@pytest.mark.asyncio
async def test_retry_with_same_key_replays_response_without_reexecuting(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = {
        **await login(client, ctx["warehouse_email"], ctx["password"]),
        "Idempotency-Key": "issue-retry-001",
    }
    payload = issue_payload(stock.inventory_id, "10")

    first = await client.post("/stock-movements/issue", json=payload, headers=headers)
    second = await client.post("/stock-movements/issue", json=payload, headers=headers)

    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert second.headers.get("idempotent-replayed") == "true"
    assert "idempotent-replayed" not in first.headers
    assert await _on_hand(stock.inventory_id) == Decimal("90.0000")


@pytest.mark.asyncio
async def test_same_key_different_payload_is_rejected(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = {
        **await login(client, ctx["warehouse_email"], ctx["password"]),
        "Idempotency-Key": "issue-reuse-001",
    }

    ok = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "10"), headers=headers
    )
    assert ok.status_code == 201

    reused = await client.post(
        "/stock-movements/issue", json=issue_payload(stock.inventory_id, "11"), headers=headers
    )
    assert reused.status_code == 422
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert await _on_hand(stock.inventory_id) == Decimal("90.0000")


@pytest.mark.asyncio
async def test_concurrent_duplicates_execute_exactly_once(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = {
        **await login(client, ctx["warehouse_email"], ctx["password"]),
        "Idempotency-Key": "issue-race-001",
    }
    payload = issue_payload(stock.inventory_id, "10")

    responses = await asyncio.gather(
        *[client.post("/stock-movements/issue", json=payload, headers=headers) for _ in range(5)]
    )
    codes = [r.status_code for r in responses]
    assert set(codes) <= {201, 409}, codes
    assert 201 in codes

    assert await _on_hand(stock.inventory_id) == Decimal("90.0000")
    async with TestingSessionLocal() as s:
        moves = (
            await s.execute(
                select(func.count())
                .select_from(StockMovement)
                .where(StockMovement.inventory_id == stock.inventory_id)
            )
        ).scalar_one()
    assert moves == 1


@pytest.mark.asyncio
async def test_keys_are_scoped_per_organization(
    client: AsyncClient, test_auth_context: dict
) -> None:
    """Two tenants may legitimately use the same key string without colliding."""
    ctx = test_auth_context
    stock = await make_stock(ctx["organization_id"])
    headers = {
        **await login(client, ctx["warehouse_email"], ctx["password"]),
        "Idempotency-Key": "shared-key",
    }
    assert (
        await client.post(
            "/stock-movements/issue", json=issue_payload(stock.inventory_id), headers=headers
        )
    ).status_code == 201

    # A different organization using the same key executes normally.
    import uuid

    from app.core.security import hash_password
    from app.models.organization import Organization
    from tests.conftest import _make_user  # noqa: PLC0415

    other_org = uuid.uuid4()
    async with TestingSessionLocal() as s:
        s.add(
            Organization(
                id=other_org,
                name="Other",
                legal_name="Other Inc",
                license_number=f"L-{other_org.hex[:8]}",
                genesis_hash="g" * 64,
            )
        )
        await s.flush()
        user = await _make_user(s, other_org, "WAREHOUSE_STAFF", hash_password(ctx["password"]))
        await s.commit()
        other_email = user.email

    other_stock = await make_stock(other_org)
    other_headers = {
        **await login(client, other_email, ctx["password"]),
        "Idempotency-Key": "shared-key",
    }
    res = await client.post(
        "/stock-movements/issue",
        json=issue_payload(other_stock.inventory_id),
        headers=other_headers,
    )
    assert res.status_code == 201
    assert "idempotent-replayed" not in res.headers
