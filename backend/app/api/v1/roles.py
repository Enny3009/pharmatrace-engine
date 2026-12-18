"""
Role & permission management.

Guard rails:
* No privilege escalation: a caller can only grant permissions they hold themselves.
* The OWNER role is immutable (no lock-out of the tenant), and system role names are reserved.
* A role still assigned to users cannot be deleted.
"""

import uuid

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest, PermissionDenied, ResourceNotFound
from app.core.permissions import PERMISSIONS, SYSTEM_ROLES, ensure_permission_catalog
from app.models.user import Permission, Role, RolePermission, User
from app.services.ledger_service import LedgerService

router = APIRouter(tags=["Roles & Permissions"])


class PermissionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    description: str | None


class RoleDetail(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    is_system: bool
    user_count: int
    permissions: list[str]


class RoleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z][A-Za-z0-9_]+$")
    description: str | None = Field(None, max_length=255)
    permissions: list[str] = Field(default_factory=list)


class RoleUpdate(BaseModel):
    description: str | None = Field(None, max_length=255)


class RolePermissionsUpdate(BaseModel):
    permissions: list[str]


def _validate_grants(actor: User, names: list[str]) -> set[str]:
    wanted = set(names)
    unknown = sorted(wanted - set(PERMISSIONS))
    if unknown:
        raise DomainError(
            "Unknown permission names.", code="UNKNOWN_PERMISSION", details={"unknown": unknown}
        )
    escalation = sorted(wanted - actor.permissions)
    if escalation:
        raise PermissionDenied(
            "You cannot grant permissions you do not hold yourself.",
            code="PRIVILEGE_ESCALATION_BLOCKED",
            details={"not_held": escalation},
        )
    return wanted


async def _load_role(
    db: AsyncSession, org_id: uuid.UUID, role_id: uuid.UUID, *, lock: bool = False
) -> Role:
    stmt = (
        select(Role)
        .where(Role.id == role_id, Role.organization_id == org_id)
        .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
        .execution_options(populate_existing=True)
    )
    if lock:
        stmt = stmt.with_for_update()
    role = (await db.execute(stmt)).scalar_one_or_none()
    if role is None:
        raise ResourceNotFound("Role not found.")
    return role


async def _detail(db: AsyncSession, role: Role) -> RoleDetail:
    users = (
        await db.execute(select(func.count()).select_from(User).where(User.role_id == role.id))
    ).scalar_one()
    return RoleDetail(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=role.name in SYSTEM_ROLES,
        user_count=users,
        permissions=sorted(rp.permission.name for rp in role.role_permissions),
    )


async def _replace_permissions(db: AsyncSession, role: Role, names: set[str]) -> None:
    catalog = await ensure_permission_catalog(db)
    await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for name in sorted(names):
        db.add(RolePermission(role_id=role.id, permission_id=catalog[name].id))
    await db.flush()


@router.get("/permissions", response_model=list[PermissionRead], summary="Permission catalog")
async def list_permissions(
    db: AsyncSession = Depends(get_db), _current_user: User = require("role.read")
) -> list[Permission]:
    return list((await db.execute(select(Permission).order_by(Permission.name))).scalars())


@router.get("/roles", response_model=list[RoleDetail], summary="List roles with their permissions")
async def list_roles(
    db: AsyncSession = Depends(get_db), current_user: User = require("role.read")
) -> list[RoleDetail]:
    roles = (
        await db.execute(
            select(Role)
            .where(Role.organization_id == current_user.organization_id)
            .options(selectinload(Role.role_permissions).selectinload(RolePermission.permission))
            .order_by(Role.name)
        )
    ).scalars()
    return [await _detail(db, r) for r in roles]


@router.get("/roles/{role_id}", response_model=RoleDetail, summary="Get role")
async def get_role(
    role_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("role.read"),
) -> RoleDetail:
    return await _detail(db, await _load_role(db, current_user.organization_id, role_id))


@router.post(
    "/roles",
    response_model=RoleDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create custom role",
)
async def create_role(
    payload: RoleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("role.manage"),
) -> RoleDetail:
    name = payload.name.upper()
    if name in SYSTEM_ROLES:
        raise DuplicateRequest(
            f"'{name}' is a reserved system role name.", code="ROLE_NAME_RESERVED"
        )
    clash = (
        await db.execute(
            select(Role.id).where(
                Role.organization_id == current_user.organization_id, Role.name == name
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(f"Role '{name}' already exists.", code="ROLE_EXISTS")
    grants = _validate_grants(current_user, payload.permissions)

    role = Role(
        organization_id=current_user.organization_id, name=name, description=payload.description
    )
    db.add(role)
    await db.flush()
    await _replace_permissions(db, role, grants)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="ROLE_CREATED",
        entity_type="ROLE",
        entity_id=role.id,
        old_values=None,
        new_values={"name": name, "permissions": sorted(grants)},
        event_type="role.created",
    )
    await db.commit()
    return await _detail(db, await _load_role(db, current_user.organization_id, role.id))


@router.patch("/roles/{role_id}", response_model=RoleDetail, summary="Update role description")
async def update_role(
    role_id: uuid.UUID,
    payload: RoleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("role.manage"),
) -> RoleDetail:
    role = await _load_role(db, current_user.organization_id, role_id, lock=True)
    old = role.description
    role.description = payload.description
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="ROLE_UPDATED",
        entity_type="ROLE",
        entity_id=role.id,
        old_values={"description": old},
        new_values={"description": role.description},
    )
    await db.commit()
    return await _detail(db, await _load_role(db, current_user.organization_id, role.id))


@router.put(
    "/roles/{role_id}/permissions", response_model=RoleDetail, summary="Replace role permissions"
)
async def set_role_permissions(
    role_id: uuid.UUID,
    payload: RolePermissionsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("role.manage"),
) -> RoleDetail:
    role = await _load_role(db, current_user.organization_id, role_id, lock=True)
    if role.name == "OWNER":
        raise PermissionDenied(
            "The OWNER role's permissions cannot be changed.", code="OWNER_ROLE_IMMUTABLE"
        )
    grants = _validate_grants(current_user, payload.permissions)
    before = sorted(rp.permission.name for rp in role.role_permissions)
    await _replace_permissions(db, role, grants)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="ROLE_PERMISSIONS_CHANGED",
        entity_type="ROLE",
        entity_id=role.id,
        old_values={"permissions": before},
        new_values={
            "permissions": sorted(grants),
            "granted": sorted(grants - set(before)),
            "revoked": sorted(set(before) - grants),
        },
        event_type="role.permissions_changed",
    )
    await db.commit()
    return await _detail(db, await _load_role(db, current_user.organization_id, role.id))


@router.delete(
    "/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete custom role"
)
async def delete_role(
    role_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("role.manage"),
) -> Response:
    role = await _load_role(db, current_user.organization_id, role_id, lock=True)
    if role.name in SYSTEM_ROLES:
        raise PermissionDenied("System roles cannot be deleted.", code="SYSTEM_ROLE_PROTECTED")
    in_use = (
        await db.execute(select(func.count()).select_from(User).where(User.role_id == role.id))
    ).scalar_one()
    if in_use:
        raise DomainError(
            "Role is still assigned to users; reassign them first.",
            code="ROLE_IN_USE",
            details={"user_count": in_use},
            status_code=409,
        )
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="ROLE_DELETED",
        entity_type="ROLE",
        entity_id=role.id,
        old_values={
            "name": role.name,
            "permissions": sorted(rp.permission.name for rp in role.role_permissions),
        },
        new_values={"deleted": True},
    )
    await db.delete(role)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
