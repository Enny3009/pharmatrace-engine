"""
Integration API keys (ERP / WMS / automation).

A key acts on behalf of the user who created it, restricted to the intersection of the key's
scopes and that user's current permissions (so deactivating or demoting the creator immediately
narrows or disables the key). Only a SHA-256 hash is stored; the secret is shown once.
Authenticate with header ``X-API-Key: ptk_<prefix>_<secret>``.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_owned
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, PermissionDenied
from app.core.permissions import PERMISSIONS
from app.models.platform import ApiKey
from app.models.user import User
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/api-keys", tags=["Integration API Keys"])


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=128, examples=["SAP ERP inventory sync"])
    permissions: list[str] = Field(..., min_length=1, examples=[["inventory.read", "product.read"]])
    expires_in_days: int | None = Field(
        90, ge=1, le=730, description="null = never expires (not recommended)"
    )


class ApiKeyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    permissions: list[str]
    created_by: uuid.UUID
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyRead):
    api_key: str = Field(..., description="Shown only once. Store it in your secret manager now.")


@router.post(
    "",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create API key (shown once)",
)
async def create_api_key(
    payload: ApiKeyCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("api_key.manage"),
) -> ApiKeyCreated:
    scopes = set(payload.permissions)
    unknown = sorted(scopes - set(PERMISSIONS))
    if unknown:
        raise DomainError(
            "Unknown permission names.", code="UNKNOWN_PERMISSION", details={"unknown": unknown}
        )
    escalation = sorted(scopes - current_user.permissions)
    if escalation:
        raise PermissionDenied(
            "An API key cannot carry permissions you do not hold.",
            code="PRIVILEGE_ESCALATION_BLOCKED",
            details={"not_held": escalation},
        )
    prefix = secrets.token_hex(4)
    raw = f"ptk_{prefix}_{secrets.token_urlsafe(32)}"
    key = ApiKey(
        organization_id=current_user.organization_id,
        name=payload.name,
        prefix=prefix,
        key_hash=hash_key(raw),
        permissions=sorted(scopes),
        created_by=current_user.id,
        expires_at=datetime.now(UTC) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None,
    )
    db.add(key)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="API_KEY_CREATED",
        entity_type="API_KEY",
        entity_id=key.id,
        old_values=None,
        new_values={
            "name": key.name,
            "prefix": prefix,
            "permissions": key.permissions,
            "expires_at": key.expires_at,
        },
        event_type="security.api_key_created",
    )
    await db.commit()
    await db.refresh(key)
    return ApiKeyCreated(**ApiKeyRead.model_validate(key).model_dump(), api_key=raw)


@router.get("", response_model=list[ApiKeyRead], summary="List API keys")
async def list_api_keys(
    include_revoked: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("api_key.manage"),
) -> list[ApiKey]:
    stmt = select(ApiKey).where(ApiKey.organization_id == current_user.organization_id)
    if not include_revoked:
        stmt = stmt.where(ApiKey.revoked_at.is_(None))
    return list((await db.execute(stmt.order_by(ApiKey.created_at.desc()))).scalars())


@router.delete("/{key_id}", response_model=ApiKeyRead, summary="Revoke API key")
async def revoke_api_key(
    key_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("api_key.manage"),
) -> ApiKey:
    key = await get_owned(
        db, ApiKey, key_id, current_user.organization_id, label="API key", lock=True
    )
    if key.revoked_at is not None:
        raise DomainError("API key is already revoked.", code="NO_CHANGE", status_code=409)
    key.revoked_at = datetime.now(UTC)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="API_KEY_REVOKED",
        entity_type="API_KEY",
        entity_id=key.id,
        old_values={"revoked_at": None},
        new_values={"revoked_at": key.revoked_at},
        event_type="security.api_key_revoked",
    )
    await db.commit()
    await db.refresh(key)
    return key
