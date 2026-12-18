"""
Inviting people: the administrator never chooses or sees a new person's password. The person
sets it through a single-use emailed link. Plus the name directory every signed-in user can read.
"""

import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.integrations.notifications import SentMessage
from app.workers import notification_tasks
from tests.conftest import TestingSessionLocal, login

NEW_PASSWORD = "Invited-Person-2026!"


@pytest.mark.asyncio
async def test_invite_sets_password_through_link(
    client: AsyncClient, test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = test_auth_context
    monkeypatch.setattr(settings, "EXPOSE_DEBUG_TOKENS", True)
    admin = await login(client, ctx["admin_email"], ctx["password"])

    res = await client.post(
        "/users",
        json={
            "email": "invited.person@testpharma.com",
            "first_name": "Invited",
            "last_name": "Person",
            "role_name": "WAREHOUSE_STAFF",
        },
        headers=admin,
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["invitation_sent"] is True
    token = body["debug_invite_token"]
    assert token

    # The email names who invited them and links to the set-password page.
    sent: list[dict] = []

    class Capture:
        def send(self, **kwargs: object) -> SentMessage:
            sent.append(kwargs)
            return SentMessage(provider_message_id="test")

    monkeypatch.setattr(notification_tasks, "email_provider", lambda: Capture())
    monkeypatch.setattr(
        notification_tasks.db_module, "worker_sessionmaker", lambda: TestingSessionLocal
    )
    assert await notification_tasks._invite_email(token, "Ada Admin") == "sent"
    assert sent[0]["to"] == "invited.person@testpharma.com"
    assert "Ada Admin has invited you" in str(sent[0]["text"])
    assert f"token={token}&invite=1" in str(sent[0]["text"])

    # Until the link is used, nobody can sign in to the account.
    refused = await client.post(
        "/auth/login", json={"email": "invited.person@testpharma.com", "password": NEW_PASSWORD}
    )
    assert refused.status_code == 401

    # A new invitation can be sent while they have not signed in.
    again = await client.post(f"/users/{body['id']}/resend-invite", headers=admin)
    assert again.status_code == 200, again.text

    check = await client.post("/auth/reset-password/check", json={"token": token})
    assert check.json() == {"usable": True}
    done = await client.post(
        "/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert done.status_code == 204, done.text
    # The page checks the link when it opens: a used link shows "already used", not the form.
    check = await client.post("/auth/reset-password/check", json={"token": token})
    assert check.json() == {"usable": False}
    unknown = await client.post("/auth/reset-password/check", json={"token": "x" * 40})
    assert unknown.json() == {"usable": False}
    await login(client, "invited.person@testpharma.com", NEW_PASSWORD)

    # Once they have signed in, invitations stop; "Forgot password" is the way back in.
    late = await client.post(f"/users/{body['id']}/resend-invite", headers=admin)
    assert late.status_code == 409
    assert late.json()["error"]["code"] == "ALREADY_SIGNED_IN"

    trail = (
        await client.get("/audit-ledger", params={"action": "invite sent"}, headers=admin)
    ).json()["items"]
    assert any(e["entity_id"] == body["id"] for e in trail)


@pytest.mark.asyncio
async def test_directory_names_everyone_for_every_role(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    staff = await login(client, ctx["warehouse_email"], ctx["password"])
    # Warehouse staff may not administer users...
    assert (await client.get("/users", headers=staff)).status_code == 403
    # ...but may see who did what.
    res = await client.get("/users/directory", headers=staff)
    assert res.status_code == 200, res.text
    people = res.json()
    assert len(people) >= 2
    assert set(people[0]) == {"id", "first_name", "last_name", "role", "is_active"}
