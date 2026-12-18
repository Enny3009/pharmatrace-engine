import uuid
from datetime import UTC, datetime

import jwt
import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.exceptions import PermissionDenied
from app.core.security import decode_token
from app.models.user import Role, RolePermission, User

security_scheme = HTTPBearer(auto_error=False)
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False, description="Integration API key")

_USER_OPTIONS = (
    selectinload(User.role)
    .selectinload(Role.role_permissions)
    .selectinload(RolePermission.permission),
    selectinload(User.organization),
)


async def _user_from_api_key(db: AsyncSession, raw_key: str) -> User:
    from app.api.v1.api_keys import hash_key
    from app.core import database as db_module
    from app.models.platform import ApiKey

    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid, expired or revoked API key."
    )
    key = (
        await db.execute(select(ApiKey).where(ApiKey.key_hash == hash_key(raw_key)))
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if key is None or key.revoked_at is not None or (key.expires_at and key.expires_at <= now):
        raise invalid
    user = (
        await db.execute(select(User).where(User.id == key.created_by).options(*_USER_OPTIONS))
    ).scalar_one()
    if not user.is_active or user.organization.status != "ACTIVE":
        raise invalid
    creator_perms = {rp.permission.name for rp in user.role.role_permissions}
    # The key acts for its creator, narrowed to the key's own scopes.
    user.permissions = frozenset(set(key.permissions) & creator_perms)
    structlog.contextvars.bind_contextvars(
        user_id=str(user.id), organization_id=str(user.organization_id), api_key=key.prefix
    )

    async with db_module.AsyncSessionLocal() as side:  # usage stamp outside the request transaction
        await side.execute(update(ApiKey).where(ApiKey.id == key.id).values(last_used_at=now))
        await side.commit()
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    api_key: str | None = Depends(api_key_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Resolves the caller from a bearer access token or an ``X-API-Key`` integration key.

    Enforces: valid signature/expiry, token type, active account, lockout window,
    tenant status, and session invalidation (tokens issued before the user's
    ``tokens_valid_after`` - set by password change / logout-all - are rejected).
    Also loads the user's effective permission set onto ``user.permissions``.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials or token expired.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        if api_key:
            return await _user_from_api_key(db, api_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_token(credentials.credentials)
        if payload.get("type") != "access":
            raise credentials_exception
        user_id = uuid.UUID(payload.get("sub", ""))
        issued_ms = int(payload.get("iat_ms", int(payload["iat"]) * 1000))
        issued_at = datetime.fromtimestamp(issued_ms / 1000, tz=UTC)
    except (jwt.PyJWTError, ValueError, KeyError):
        raise credentials_exception from None

    user = (
        await db.execute(
            select(User)
            .where(User.id == user_id)
            .options(
                selectinload(User.role)
                .selectinload(Role.role_permissions)
                .selectinload(RolePermission.permission),
                selectinload(User.organization),
            )
        )
    ).scalar_one_or_none()

    if user is None:
        raise credentials_exception

    if user.tokens_valid_after is not None and issued_at <= user.tokens_valid_after:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="User account is deactivated."
        )

    if user.organization.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Organization is {user.organization.status}; access is suspended.",
        )

    if user.locked_until and user.locked_until > datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account locked due to excessive failed attempts until {user.locked_until.isoformat()}.",
        )

    user.permissions = frozenset(rp.permission.name for rp in user.role.role_permissions)
    structlog.contextvars.bind_contextvars(
        user_id=str(user.id), organization_id=str(user.organization_id)
    )
    return user


class RequirePermission:
    """
    RBAC dependency: the caller's role must grant *all* listed permissions.

        current_user: User = Depends(RequirePermission("inventory.adjust"))
    """

    def __init__(self, *permissions: str) -> None:
        from app.core.permissions import PERMISSIONS

        unknown = [p for p in permissions if p not in PERMISSIONS]
        if unknown:  # fail fast at import time on typos
            raise ValueError(f"Unknown permission(s): {unknown}")
        self.permissions = frozenset(permissions)

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        missing = self.permissions - current_user.permissions
        if missing:
            raise PermissionDenied(
                "Your role does not grant the permission required for this action.",
                code="INSUFFICIENT_PERMISSIONS",
                details={"required": sorted(self.permissions), "missing": sorted(missing)},
            )
        return current_user


def require(*permissions: str) -> User:
    """Shorthand: ``current_user: User = require("batch.release")``."""
    return Depends(RequirePermission(*permissions))  # type: ignore[no-any-return]
