"""
21 CFR Part 11 electronic signatures (§11.50 signature manifestation, §11.70 record linking,
§11.200 two-component re-authentication).

``sign`` re-verifies the signer's password (on top of the session token), then binds WHO, WHAT
(meaning), WHEN and a SHA-256 digest of the exact record state into an immutable signature row.
A failed re-authentication is itself written to the audit ledger and committed before the
error is raised, so failed signing attempts can never be rolled away.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_request_id
from app.core.exceptions import AuthenticationFailed, DomainError
from app.core.security import verify_password_async
from app.models.signature import ElectronicSignature
from app.models.user import User
from app.services.audit_service import AuditService


class SignatureService:
    @staticmethod
    async def sign(
        db: AsyncSession,
        request: Request,
        user: User,
        *,
        entity_type: str,
        entity_id: uuid.UUID,
        meaning: str,
        allowed_meanings: set[str],
        reauth_password: str,
        snapshot: dict[str, Any],
    ) -> ElectronicSignature:
        if meaning not in allowed_meanings:
            raise DomainError(
                f"Signature meaning must be one of {sorted(allowed_meanings)} for this action.",
                code="INVALID_SIGNATURE_MEANING",
                details={"provided": meaning},
                status_code=409,
            )
        if not await verify_password_async(reauth_password, user.password_hash):
            await AuditService.append_audit_entry(
                db=db,
                organization_id=user.organization_id,
                user_id=user.id,
                action="UNAUTHORIZED_SIGNATURE_ATTEMPT",
                entity_type=entity_type,
                entity_id=entity_id,
                old_values=None,
                new_values={
                    "meaning": meaning,
                    "error": "Interactive password re-authentication failed.",
                },
                request_id=get_request_id(),
            )
            await db.commit()
            raise AuthenticationFailed(
                "Electronic signature authentication failed. Invalid password credentials.",
                code="SIGNATURE_REAUTH_FAILED",
            )

        signed_at = datetime.now(UTC)
        manifest = {
            **{
                k: (str(v) if not isinstance(v, (str, int, float, bool, type(None))) else v)
                for k, v in snapshot.items()
            },
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "signer_id": str(user.id),
            "signer_name": f"{user.first_name} {user.last_name}",
            "signature_meaning": meaning,
            "signed_at": signed_at.isoformat(),
        }
        digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()
        signature = ElectronicSignature(
            organization_id=user.organization_id,
            entity_type=entity_type,
            entity_id=entity_id,
            user_id=user.id,
            signature_meaning=meaning,
            snapshot_payload_hash=digest,
            signature_timestamp=signed_at,
            ip_address=request.client.host if request.client else "0.0.0.0",  # noqa: S104
            signer_name=manifest["signer_name"],
            reason=str(snapshot["reason"]) if snapshot.get("reason") else None,
        )
        db.add(signature)
        await db.flush()
        return signature
