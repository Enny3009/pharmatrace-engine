"""
Read-only access to the hash-chained audit ledger (ALCOA+).

There is deliberately no create/update/delete endpoint: entries are only ever appended by the
backend inside business transactions. Also mounted at /audit-logs (guideline 2 path).
"""

import re
import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import ResourceNotFound
from app.models.audit import AuditLedger
from app.models.user import User
from app.schemas.audit import AuditLedgerRead, IntegrityVerificationResponse
from app.schemas.common import PaginatedResponse
from app.services.audit_service import AuditService

router = APIRouter(prefix="/audit-ledger", tags=["Cryptographic Audit Ledger (ALCOA+)"])


@router.get(
    "", response_model=PaginatedResponse[AuditLedgerRead], summary="Search the audit ledger"
)
async def list_audit_ledger(
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    request_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("audit.read"),
) -> PaginatedResponse[AuditLedgerRead]:
    stmt = select(AuditLedger).where(AuditLedger.organization_id == current_user.organization_id)
    if user_id:
        stmt = stmt.where(AuditLedger.user_id == user_id)
    if action:
        # Actions are stored as BATCH_FINAL_RELEASE_21CFR and the like. Match every word
        # the user typed ("batch release", "batch.released", "release") anywhere in the name.
        for word in re.findall(r"[A-Za-z0-9]+", action):
            stmt = stmt.where(AuditLedger.action.ilike(f"%{word.upper()}%"))
    if entity_type:
        stmt = stmt.where(AuditLedger.entity_type == entity_type.upper())
    if entity_id:
        stmt = stmt.where(AuditLedger.entity_id == entity_id)
    if request_id:
        stmt = stmt.where(AuditLedger.request_id == request_id)
    if date_from:
        stmt = stmt.where(func.date(AuditLedger.created_at) >= date_from)
    if date_to:
        stmt = stmt.where(func.date(AuditLedger.created_at) <= date_to)
    return await paginate(
        db,
        stmt,
        params,
        AuditLedgerRead,
        sortable={"id": AuditLedger.id, "created_at": AuditLedger.created_at},
        default_sort=AuditLedger.id,
    )


@router.get(
    "/entity/{entity_type}/{entity_id}",
    response_model=list[AuditLedgerRead],
    summary="Complete change history of one record",
)
async def entity_history(
    entity_type: str,
    entity_id: uuid.UUID,
    limit: int = Query(500, ge=1, le=2000),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("audit.read"),
) -> list[AuditLedger]:
    return list(
        (
            await db.execute(
                select(AuditLedger)
                .where(
                    AuditLedger.organization_id == current_user.organization_id,
                    AuditLedger.entity_type == entity_type.upper(),
                    AuditLedger.entity_id == entity_id,
                )
                .order_by(AuditLedger.id)
                .limit(limit)
            )
        ).scalars()
    )


@router.get("/{entry_id}", response_model=AuditLedgerRead, summary="Get one audit entry")
async def get_audit_entry(
    entry_id: int, db: AsyncSession = Depends(get_db), current_user: User = require("audit.read")
) -> AuditLedger:
    entry = (
        await db.execute(
            select(AuditLedger).where(
                AuditLedger.id == entry_id,
                AuditLedger.organization_id == current_user.organization_id,
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise ResourceNotFound("Audit entry not found.")
    return entry


@router.post(
    "/verify-integrity",
    response_model=IntegrityVerificationResponse,
    summary="Recompute the full SHA-256 chain from the genesis hash",
)
async def verify_audit_integrity(
    db: AsyncSession = Depends(get_db),
    current_user: User = require("audit.verify"),
) -> IntegrityVerificationResponse:
    report = await AuditService.verify_chain_integrity(
        db=db, organization_id=current_user.organization_id
    )
    return IntegrityVerificationResponse(**report)


alias_router = APIRouter(prefix="/audit-logs", include_in_schema=False)
for _route in router.routes:
    alias_router.add_api_route(
        _route.path.removeprefix("/audit-ledger"),  # type: ignore[attr-defined]
        _route.endpoint,  # type: ignore[attr-defined]
        methods=list(_route.methods),  # type: ignore[attr-defined]
        response_model=_route.response_model,  # type: ignore[attr-defined]
    )
