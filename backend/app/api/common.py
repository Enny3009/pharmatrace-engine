"""
Shared building blocks for routers: tenant-scoped lookups, pagination, sorting, audited updates.

Every lookup goes through ``get_owned`` so tenant isolation is enforced in one place: a record
belonging to another organization is indistinguishable from one that does not exist (404).
"""

import uuid
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFound
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.services.ledger_service import LedgerService

M = TypeVar("M")
S = TypeVar("S", bound=BaseModel)

MAX_PAGE_SIZE = 100


@dataclass
class PageParams:
    page: int
    limit: int
    sort_by: str | None
    sort_order: Literal["asc", "desc"]

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


def page_params(
    page: int = Query(1, ge=1, description="1-based page number"),
    limit: int = Query(
        50, ge=1, le=MAX_PAGE_SIZE, description=f"Items per page (max {MAX_PAGE_SIZE})"
    ),
    sort_by: str | None = Query(None, description="Column to sort by"),
    sort_order: Literal["asc", "desc"] = Query("desc"),
) -> PageParams:
    return PageParams(page=page, limit=limit, sort_by=sort_by, sort_order=sort_order)


async def get_owned(
    db: AsyncSession,
    model: type[M],
    obj_id: uuid.UUID,
    organization_id: uuid.UUID,
    *,
    label: str | None = None,
    lock: bool = False,
    options: list[Any] | None = None,
) -> M:
    stmt = select(model).where(model.id == obj_id, model.organization_id == organization_id)  # type: ignore[attr-defined]
    if options:
        stmt = stmt.options(*options)
    if lock:
        stmt = stmt.with_for_update()
    obj = (await db.execute(stmt)).scalar_one_or_none()
    if obj is None:
        raise ResourceNotFound(f"{label or model.__name__} not found.")
    return obj


async def paginate(
    db: AsyncSession,
    stmt: Select[Any],
    params: PageParams,
    schema: type[S],
    *,
    sortable: dict[str, Any],
    default_sort: Any,
) -> PaginatedResponse[S]:
    """Counts, sorts (whitelisted columns only) and pages a SELECT, mapping rows to ``schema``."""
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    column = sortable.get(params.sort_by or "", default_sort)
    ordered = stmt.order_by(column.asc() if params.sort_order == "asc" else column.desc())
    rows = (await db.execute(ordered.offset(params.offset).limit(params.limit))).scalars().unique()
    return PaginatedResponse.build(
        [schema.model_validate(r) for r in rows], total, params.page, params.limit
    )


async def apply_update(
    db: AsyncSession,
    obj: Any,
    changes: dict[str, Any],
    *,
    actor: User,
    action: str,
    entity_type: str,
    event_type: str | None = None,
) -> dict[str, Any]:
    """Applies a PATCH and records old/new values in the audit ledger. Returns the real diff."""
    diff = {k: v for k, v in changes.items() if getattr(obj, k) != v}
    if not diff:
        return {}
    old = {k: getattr(obj, k) for k in diff}
    for key, value in diff.items():
        setattr(obj, key, value)
    await LedgerService.record(
        db,
        organization_id=actor.organization_id,
        user_id=actor.id,
        action=action,
        entity_type=entity_type,
        entity_id=obj.id,
        old_values=old,
        new_values=diff,
        event_type=event_type,
    )
    return diff
