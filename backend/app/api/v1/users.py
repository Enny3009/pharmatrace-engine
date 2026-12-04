"""User administration. Users are never hard-deleted (ALCOA+ attributability): they are deactivated."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.common import PageParams, apply_update, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest, PermissionDenied, ResourceNotFound
from app.core.security import hash_password
from app.models.user import Role, RolePermission, User
from app.schemas.common import PaginatedResponse
from app.schemas.user import UserCreate, UserRead, UserRoleChange, UserStatusChange, UserUpdate
from app.services.auth_service import AuthService
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/users", tags=["User Management"])

_SORTABLE = {
    "email": User.email,
    "first_name": User.first_name,
    "last_name": User.last_name,
    "created_at": User.created_at,
}


async def _load(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, *, lock: bool = False
) -> User:
    return await get_owned(
        db, User, user_id, org_id, label="User", lock=lock, options=[selectinload(User.role)]
    )


async def _role(db: AsyncSession, actor: User, role_name: str) -> Role:
    role = (
        await db.execute(
            select(Role)
            .where(
                Role.organization_id == actor.organization_id,
                Role.name == role_name.strip().upper(),
            )
            .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
        )
    ).scalar_one_or_none()
    if role is None:
        raise ResourceNotFound(f"Role '{role_name}' does not exist in your organization.")
    granted = {rp.permission.name for rp in role.role_permissions}
    escalation = sorted(granted - actor.permissions)
    if escalation:
        raise PermissionDenied(
            "You cannot assign a role with permissions you do not hold yourself.",
            code="PRIVILEGE_ESCALATION_BLOCKED",
            details={"not_held": escalation},
        )
    return role


async def _reload(db: AsyncSession, user_id: uuid.UUID) -> User:
    return (
        await db.execute(
            select(User)
            .where(User.id == user_id)
            .options(selectinload(User.role))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@router.get("", response_model=PaginatedResponse[UserRead], summary="List users")
async def list_users(
    search: str | None = Query(None, description="Matches email, first or last name"),
    is_active: bool | None = None,
    role: str | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.read"),
) -> PaginatedResponse[UserRead]:
    stmt = (
        select(User)
        .where(User.organization_id == current_user.organization_id)
        .options(selectinload(User.role))
    )
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(User.email.ilike(like), User.first_name.ilike(like), User.last_name.ilike(like))
        )
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    if role:
        stmt = stmt.join(Role, Role.id == User.role_id).where(Role.name == role.upper())
    return await paginate(
        db, stmt, params, UserRead, sortable=_SORTABLE, default_sort=User.created_at
    )


@router.post(
    "", response_model=UserRead, status_code=status.HTTP_201_CREATED, summary="Create / invite user"
)
async def create_user(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.manage"),
) -> User:
    email = payload.email.lower().strip()
    clash = (
        await db.execute(
            select(User.id).where(
                User.organization_id == current_user.organization_id, User.email == email
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(f"User with email '{email}' already exists.", code="USER_EXISTS")
    role = await _role(db, current_user, payload.role_name)

    user = User(
        organization_id=current_user.organization_id,
        role_id=role.id,
        email=email,
        password_hash=hash_password(payload.password),
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        phone=payload.phone,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="USER_CREATED",
        entity_type="USER",
        entity_id=user.id,
        old_values=None,
        new_values={"email": email, "role": role.name},
        event_type="user.created",
    )
    await db.commit()
    return await _reload(db, user.id)


@router.get("/{user_id}", response_model=UserRead, summary="Get user")
async def get_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.read"),
) -> User:
    return await _load(db, current_user.organization_id, user_id)


@router.patch("/{user_id}", response_model=UserRead, summary="Update user profile fields")
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.manage"),
) -> User:
    user = await _load(db, current_user.organization_id, user_id, lock=True)
    await apply_update(
        db,
        user,
        payload.model_dump(exclude_unset=True),
        actor=current_user,
        action="USER_UPDATED",
        entity_type="USER",
    )
    await db.commit()
    return await _reload(db, user.id)


@router.patch("/{user_id}/role", response_model=UserRead, summary="Change a user's role")
async def change_role(
    user_id: uuid.UUID,
    payload: UserRoleChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.manage"),
) -> User:
    if user_id == current_user.id:
        raise PermissionDenied("You cannot change your own role.", code="SELF_ROLE_CHANGE_BLOCKED")
    user = await _load(db, current_user.organization_id, user_id, lock=True)
    if user.role.name == "OWNER":
        raise PermissionDenied(
            "The organization owner's role cannot be changed here.", code="OWNER_PROTECTED"
        )
    role = await _role(db, current_user, payload.role_name)
    old_role = user.role.name
    user.role_id = role.id
    # New privileges apply on the next request (permissions are loaded per request); revoke
    # refresh tokens so long-lived sessions re-authenticate under the new role.
    await AuthService.revoke_all_sessions(db, user)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="USER_ROLE_CHANGED",
        entity_type="USER",
        entity_id=user.id,
        old_values={"role": old_role},
        new_values={"role": role.name},
        event_type="user.role_changed",
    )
    await db.commit()
    return await _reload(db, user.id)


@router.patch("/{user_id}/status", response_model=UserRead, summary="Activate or deactivate a user")
async def change_status(
    user_id: uuid.UUID,
    payload: UserStatusChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.manage"),
) -> User:
    return await _set_active(db, current_user, user_id, payload.is_active, payload.reason)


@router.delete("/{user_id}", response_model=UserRead, summary="Deactivate user (soft delete)")
async def deactivate_user(
    user_id: uuid.UUID,
    reason: str = Query("Deactivated by administrator", min_length=3, max_length=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("user.manage"),
) -> User:
    return await _set_active(db, current_user, user_id, False, reason)


async def _set_active(
    db: AsyncSession, actor: User, user_id: uuid.UUID, active: bool, reason: str
) -> User:
    if user_id == actor.id and not active:
        raise PermissionDenied(
            "You cannot deactivate your own account.", code="SELF_DEACTIVATION_BLOCKED"
        )
    user = await _load(db, actor.organization_id, user_id, lock=True)
    if user.role.name == "OWNER" and not active:
        raise PermissionDenied(
            "The organization owner cannot be deactivated.", code="OWNER_PROTECTED"
        )
    if user.is_active == active:
        raise DomainError(
            f"User is already {'active' if active else 'inactive'}.",
            code="NO_CHANGE",
            status_code=409,
        )
    user.is_active = active
    if not active:
        await AuthService.revoke_all_sessions(db, user)
    else:
        user.failed_login_attempts = 0
        user.locked_until = None
    await LedgerService.record(
        db,
        organization_id=actor.organization_id,
        user_id=actor.id,
        action="USER_ACTIVATED" if active else "USER_DEACTIVATED",
        entity_type="USER",
        entity_id=user.id,
        old_values={"is_active": not active},
        new_values={"is_active": active, "reason": reason},
        event_type="user.status_changed",
    )
    await db.commit()
    return await _reload(db, user.id)
