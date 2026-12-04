import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.permissions import DEFAULT_ROLE_PERMISSIONS
from app.core.security import hash_password
from app.models.audit import AuditLedger
from app.models.organization import Organization
from tests.conftest import TestingSessionLocal, _make_user, login

NEW_PASSWORD = "Another-Strong-Passphrase-2026"


async def _tokens(client: AsyncClient, email: str, password: str) -> dict:
    res = await client.post("/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_register_provisions_roles_and_me_lists_permissions(client: AsyncClient) -> None:
    suffix = uuid.uuid4().hex[:8]
    res = await client.post(
        "/auth/register",
        json={
            "organization_name": "Acme Biologics",
            "legal_name": "Acme Biologics GmbH",
            "license_number": f"EU-GMP-{suffix}",
            "admin_email": f"owner-{suffix}@acme-bio.example.com",
            "admin_password": "Correct-Horse-Battery-Staple-9",
            "admin_first_name": "Ada",
            "admin_last_name": "Owner",
        },
    )
    assert res.status_code == 201, res.text
    assert res.json()["role"]["name"] == "OWNER"

    tokens = await _tokens(
        client, f"owner-{suffix}@acme-bio.example.com", "Correct-Horse-Battery-Staple-9"
    )
    me = (await client.get("/auth/me", headers=_bearer(tokens["access_token"]))).json()
    assert set(me["permissions"]) == set(DEFAULT_ROLE_PERMISSIONS["OWNER"])

    roles = (await client.get("/roles", headers=_bearer(tokens["access_token"]))).json()
    assert {r["name"] for r in roles} == set(DEFAULT_ROLE_PERMISSIONS)
    viewer = next(r for r in roles if r["name"] == "VIEWER")
    assert all(p.endswith(".read") for p in viewer["permissions"])


@pytest.mark.asyncio
async def test_register_refuses_an_email_already_used_in_any_organization(
    client: AsyncClient, test_auth_context: dict
) -> None:
    suffix = uuid.uuid4().hex[:8]
    res = await client.post(
        "/auth/register",
        json={
            "organization_name": "Second Site",
            "legal_name": "Second Site Ltd",
            "license_number": f"EU-GMP-{suffix}",
            "admin_email": test_auth_context["admin_email"].upper(),  # case must not matter
            "admin_password": "Correct-Horse-Battery-Staple-9",
            "admin_first_name": "Dup",
            "admin_last_name": "Licate",
        },
    )
    assert res.status_code == 409, res.text
    assert res.json()["error"]["code"] == "EMAIL_TAKEN"

    async with TestingSessionLocal() as db:
        orgs = (
            await db.execute(
                select(Organization).where(Organization.license_number == f"EU-GMP-{suffix}")
            )
        ).scalars()
        assert list(orgs) == []  # nothing half-created


@pytest.mark.asyncio
async def test_refresh_rotation_and_reuse_detection(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    first = await _tokens(client, ctx["admin_email"], ctx["password"])

    rotated = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert rotated.status_code == 200
    second = rotated.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert (
        await client.get("/auth/me", headers=_bearer(second["access_token"]))
    ).status_code == 200

    # Replaying the already-rotated token is treated as theft...
    replay = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"
    # ...which revokes the legitimate successor too.
    successor = await client.post("/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert successor.status_code == 401

    async with TestingSessionLocal() as s:
        actions = set(
            (
                await s.execute(
                    select(AuditLedger.action).where(AuditLedger.entity_id == ctx["admin_id"])
                )
            ).scalars()
        )
    assert {"LOGIN_SUCCEEDED", "REFRESH_TOKEN_REUSE_DETECTED"} <= actions


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token(client: AsyncClient, test_auth_context: dict) -> None:
    ctx = test_auth_context
    tokens = await _tokens(client, ctx["admin_email"], ctx["password"])
    assert (
        await client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    ).status_code == 204
    res = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_change_password_kills_existing_sessions_immediately(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    tokens = await _tokens(client, ctx["qa_email"], ctx["password"])
    headers = _bearer(tokens["access_token"])

    wrong = await client.post(
        "/auth/change-password",
        json={"current_password": "nope", "new_password": NEW_PASSWORD},
        headers=headers,
    )
    assert wrong.status_code == 401

    ok = await client.post(
        "/auth/change-password",
        json={"current_password": ctx["password"], "new_password": NEW_PASSWORD},
        headers=headers,
    )
    assert ok.status_code == 204

    # Old access token and old refresh token are both dead.
    assert (await client.get("/auth/me", headers=headers)).status_code == 401
    assert (
        await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    ).status_code == 401
    # Old password no longer works; new one does.
    assert (
        await client.post(
            "/auth/login", json={"email": ctx["qa_email"], "password": ctx["password"]}
        )
    ).status_code == 401
    await login(client, ctx["qa_email"], NEW_PASSWORD)


@pytest.mark.asyncio
async def test_forgot_and_reset_password(
    client: AsyncClient, test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = test_auth_context
    monkeypatch.setattr(settings, "EXPOSE_DEBUG_TOKENS", True)

    unknown = await client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
    known = await client.post("/auth/forgot-password", json={"email": ctx["warehouse_email"]})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json()["message"] == known.json()["message"]  # no account enumeration
    token = known.json()["debug_reset_token"]
    assert token and unknown.json()["debug_reset_token"] is None

    reset = await client.post(
        "/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert reset.status_code == 204
    again = await client.post(
        "/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD + "x"}
    )
    assert again.json()["error"]["code"] == "INVALID_RESET_TOKEN"  # single use
    await login(client, ctx["warehouse_email"], NEW_PASSWORD)


@pytest.mark.asyncio
async def test_lockout_after_repeated_failures(
    client: AsyncClient, test_auth_context: dict
) -> None:
    ctx = test_auth_context
    for _ in range(settings.MAX_FAILED_LOGINS - 1):
        res = await client.post(
            "/auth/login", json={"email": ctx["manager_email"], "password": "wrong-password"}
        )
        assert res.json()["error"]["code"] == "INVALID_CREDENTIALS"
    locked = await client.post(
        "/auth/login", json={"email": ctx["manager_email"], "password": "wrong-password"}
    )
    assert locked.status_code == 403
    assert locked.json()["error"]["code"] == "ACCOUNT_LOCKED"
    # Even the correct password is refused while locked.
    blocked = await client.post(
        "/auth/login", json={"email": ctx["manager_email"], "password": ctx["password"]}
    )
    assert blocked.status_code in (401, 403)


@pytest.mark.asyncio
async def test_email_is_unique_across_organizations(
    client: AsyncClient, test_auth_context: dict
) -> None:
    """One email = one account platform-wide, enforced by the API and by the database."""
    ctx = test_auth_context
    other_org = uuid.uuid4()
    async with TestingSessionLocal() as s:
        s.add(
            Organization(
                id=other_org,
                name="Other",
                legal_name="Other",
                license_number=f"L-{other_org.hex[:8]}",
                genesis_hash="a" * 64,
            )
        )
        await s.flush()
        outsider = await _make_user(s, other_org, "VIEWER", hash_password("Other-Tenant-2026!"))
        await s.commit()
        outsider_email = outsider.email

    # The API refuses to invite someone whose email is already used in another organization.
    headers = await login(client, ctx["admin_email"], ctx["password"])
    res = await client.post(
        "/users",
        headers=headers,
        json={
            "email": outsider_email,
            "password": "Correct-Horse-Battery-Staple-9",
            "first_name": "Twin",
            "last_name": "Account",
            "role_name": "VIEWER",
        },
    )
    assert res.status_code == 409, res.text
    assert res.json()["error"]["code"] == "EMAIL_TAKEN"

    # The database is the last line of defence.
    async with TestingSessionLocal() as s:
        twin = await _make_user(s, ctx["organization_id"], "VIEWER", hash_password("x" * 12))
        twin.email = outsider_email
        with pytest.raises(IntegrityError):
            await s.commit()
