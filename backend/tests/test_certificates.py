"""Certificate of Analysis issuance into WORM storage (requires MinIO; skipped otherwise)."""

import uuid

import pytest
from httpx import AsyncClient
from minio.error import S3Error
from sqlalchemy import update

from app.core.config import settings
from app.core.storage import get_minio_client
from app.models.batch import Batch
from app.models.organization import Organization
from tests.conftest import TestingSessionLocal, login
from tests.factories import make_stock


def _minio_ok() -> bool:
    try:
        get_minio_client().list_buckets()
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _minio_ok(), reason="MinIO not reachable")


@pytest.mark.asyncio
async def test_coa_is_issued_once_worm_locked_and_tamper_evident(
    client: AsyncClient, test_auth_context: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fresh bucket so Object Lock is enabled regardless of previous local state.
    monkeypatch.setattr(settings, "MINIO_BUCKET_COA", f"coa-test-{uuid.uuid4().hex[:8]}")
    ctx = test_auth_context
    stock = await make_stock(
        ctx["organization_id"], quality_status="PENDING", release_status="UNRELEASED"
    )
    async with (
        TestingSessionLocal() as s
    ):  # batch created by someone else, so the admin may release it
        await s.execute(
            update(Batch).where(Batch.id == stock.batch_id).values(created_by=ctx["warehouse_id"])
        )
        org = await s.get(Organization, ctx["organization_id"])
        assert org is not None
        await s.commit()
    admin = await login(client, ctx["admin_email"], ctx["password"])

    not_released = await client.get(f"/certificates/{stock.batch_id}/download", headers=admin)
    assert not_released.status_code == 400

    released = await client.post(
        f"/batches/{stock.batch_id}/release",
        json={
            "reauth_password": ctx["password"],
            "signature_meaning": "FINAL_RELEASE",
            "release_notes": "All specs met",
        },
        headers=admin,
    )
    assert released.status_code == 200, released.text

    first = await client.get(f"/certificates/{stock.batch_id}/download", headers=admin)
    assert first.status_code == 200 and first.content.startswith(b"%PDF")
    second = await client.get(f"/certificates/{stock.batch_id}/download", headers=admin)
    assert second.content == first.content  # served from storage, never regenerated

    meta = (await client.get(f"/certificates/{stock.batch_id}", headers=admin)).json()
    assert meta["issued"] and meta["worm_protected"] and meta["retain_until"]

    client_s3 = get_minio_client()
    stat = client_s3.stat_object(settings.MINIO_BUCKET_COA, meta["object_key"])
    with pytest.raises(S3Error):  # COMPLIANCE-mode retention: the locked version cannot be deleted
        client_s3.remove_object(
            settings.MINIO_BUCKET_COA, meta["object_key"], version_id=stat.version_id
        )

    # Uploading a forged file creates a newer version; the API detects the hash mismatch.
    import io

    forged = b"%PDF-1.4 forged"
    client_s3.put_object(
        settings.MINIO_BUCKET_COA, meta["object_key"], io.BytesIO(forged), len(forged)
    )
    tampered = await client.get(f"/certificates/{stock.batch_id}/download", headers=admin)
    assert tampered.status_code == 409
