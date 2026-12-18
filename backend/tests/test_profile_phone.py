import pytest
from httpx import AsyncClient

from tests.conftest import login


@pytest.mark.asyncio
async def test_mobile_number_must_be_international(
    client: AsyncClient, test_auth_context: dict
) -> None:
    """SMS alerts need an E.164 number, so anything else is refused with a clear hint."""
    ctx = test_auth_context
    headers = await login(client, ctx["qa_email"], ctx["password"])

    refused = await client.patch("/auth/me", json={"phone": "12345"}, headers=headers)
    assert refused.status_code == 422
    errors = refused.json()["error"]["details"]["errors"]
    assert errors[0]["field"].endswith("phone")
    assert "international format" in errors[0]["message"]

    saved = await client.patch("/auth/me", json={"phone": "+1 415 555-0100"}, headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["phone"] == "+14155550100"

    cleared = await client.patch("/auth/me", json={"phone": ""}, headers=headers)
    assert cleared.json()["phone"] is None
