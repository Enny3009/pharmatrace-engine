"""Certificates of Analysis for released batches."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_owned
from app.api.deps import require
from app.core.database import get_db
from app.models.batch import Batch
from app.models.platform import BatchCertificate
from app.models.signature import ElectronicSignature
from app.models.user import User
from app.services.certificate_service import CertificateService

router = APIRouter(prefix="/certificates", tags=["Certificates of Analysis (21 CFR CoA)"])


class CertificateMetadata(BaseModel):
    batch_id: uuid.UUID
    batch_number: str
    lot_number: str
    release_status: str
    quality_status: str
    available: bool
    object_key: str
    release_signature_id: uuid.UUID | None
    released_by: uuid.UUID | None
    released_at: datetime | None
    snapshot_hash: str | None
    issued: bool = False
    file_sha256: str | None = None
    worm_protected: bool = False
    retain_until: datetime | None = None
    download_url: str


@router.get(
    "/{batch_id}", response_model=CertificateMetadata, summary="Certificate of Analysis metadata"
)
async def certificate_metadata(
    batch_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("certificate.read"),
) -> CertificateMetadata:
    batch = await get_owned(db, Batch, batch_id, current_user.organization_id, label="Batch")
    signature = (
        await db.execute(
            select(ElectronicSignature)
            .where(
                ElectronicSignature.entity_type == "BATCH",
                ElectronicSignature.entity_id == batch.id,
                ElectronicSignature.signature_meaning.in_(("FINAL_RELEASE", "QC_APPROVED")),
            )
            .order_by(ElectronicSignature.signature_timestamp.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    cert = (
        await db.execute(select(BatchCertificate).where(BatchCertificate.batch_id == batch.id))
    ).scalar_one_or_none()
    return CertificateMetadata(
        batch_id=batch.id,
        batch_number=batch.batch_number,
        lot_number=batch.lot_number,
        release_status=batch.release_status,
        quality_status=batch.quality_status,
        available=batch.release_status == "RELEASED" and signature is not None,
        object_key=cert.object_key if cert else CertificateService.object_key(batch),
        release_signature_id=signature.id if signature else None,
        released_by=signature.user_id if signature else None,
        released_at=signature.signature_timestamp if signature else None,
        snapshot_hash=signature.snapshot_payload_hash if signature else None,
        issued=cert is not None,
        file_sha256=cert.sha256 if cert else None,
        worm_protected=cert.worm_protected if cert else False,
        retain_until=cert.retain_until if cert else None,
        download_url=f"/api/v1/certificates/{batch.id}/download",
    )


@router.get("/{batch_id}/download", summary="Download the signed Certificate of Analysis (PDF)")
async def download_certificate(
    batch_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("certificate.read"),
) -> Response:
    # Served from WORM storage after SHA-256 verification (issued on first request if the async
    # worker has not done it yet).
    pdf_bytes = await CertificateService.fetch_verified(db, current_user.organization_id, batch_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename=Certificate_of_Analysis_{batch_id}.pdf"},
    )
