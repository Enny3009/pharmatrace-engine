# app/api/v1/reports.py
"""Operational & compliance reports (JSON) and asynchronous CSV/XLSX exports."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_owned
from app.api.deps import require
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import DomainError
from app.core.storage import get_object_bytes
from app.models.approval import ApprovalRequest
from app.models.batch import Batch
from app.models.compliance import ComplianceIncident
from app.models.inventory import Inventory
from app.models.platform import ReportExport
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder
from app.models.supplier import Supplier
from app.models.temperature import TemperatureExcursion
from app.models.user import User
from app.schemas.report import ExecutiveSummaryReport
from app.services.ledger_service import LedgerService
from app.services.report_service import REPORTS, ReportFilters, default_period

router = APIRouter(prefix="/reports", tags=["Compliance & Inventory Reports"])


class ReportResponse(BaseModel):
    report: str
    generated_at: datetime
    filters: dict[str, str | None]
    row_count: int
    rows: list[dict[str, Any]]


class ExportRequest(BaseModel):
    report_type: Literal[
        "INVENTORY",
        "STOCK_MOVEMENTS",
        "EXPIRY",
        "TEMPERATURE",
        "COMPLIANCE",
        "PURCHASE_ORDERS",
        "SUPPLIERS",
        "WAREHOUSES",
        "AUDIT",
    ]
    format: Literal["CSV", "XLSX"] = "CSV"
    date_from: date | None = None
    date_to: date | None = None
    warehouse_id: uuid.UUID | None = None
    product_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None


class ExportFormatOnly(BaseModel):
    format: Literal["CSV", "XLSX"] = "CSV"
    date_from: date | None = None
    date_to: date | None = None
    warehouse_id: uuid.UUID | None = None


class ExportJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    report_type: str
    file_format: str
    filters: dict[str, Any]
    status: str
    row_count: int | None
    error_message: str | None
    requested_by: uuid.UUID
    created_at: datetime
    completed_at: datetime | None
    download_url: str | None = Field(None)


def _filters(
    date_from: date | None = None,
    date_to: date | None = None,
    warehouse_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    supplier_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> ReportFilters:
    if date_from and date_to and date_from > date_to:
        raise DomainError(
            "The start date must be on or before the end date.", code="INVALID_DATE_RANGE"
        )
    return ReportFilters(date_from, date_to, warehouse_id, product_id, supplier_id, batch_id)


async def _run(
    db: AsyncSession, user: User, report: str, f: ReportFilters, *, activity: bool = False
) -> ReportResponse:
    if activity:
        f = default_period(f)
    rows = await REPORTS[report](db, user.organization_id, f)
    return ReportResponse(
        report=report,
        generated_at=datetime.now(UTC),
        filters=f.as_dict(),
        row_count=len(rows),
        rows=rows,
    )


@router.get(
    "/inventory", response_model=ReportResponse, summary="Stock by product, batch and location"
)
async def inventory_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "INVENTORY", f)


@router.get(
    "/stock-movements",
    response_model=ReportResponse,
    summary="Movement ledger (defaults to last 30 days)",
)
async def stock_movements_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "STOCK_MOVEMENTS", f, activity=True)


@router.get(
    "/expiry",
    response_model=ReportResponse,
    summary="Batches with stock, bucketed by days to expiry",
)
async def expiry_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "EXPIRY", f)


@router.get(
    "/temperature", response_model=ReportResponse, summary="Temperature adherence per location"
)
async def temperature_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "TEMPERATURE", f, activity=True)


@router.get(
    "/compliance",
    response_model=ReportResponse,
    summary="Incidents by type/severity with resolution times",
)
async def compliance_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "COMPLIANCE", f, activity=True)


@router.get(
    "/purchase-orders",
    response_model=ReportResponse,
    summary="Purchase orders, ordered vs received",
)
async def purchase_orders_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "PURCHASE_ORDERS", f, activity=True)


@router.get("/suppliers", response_model=ReportResponse, summary="Supplier performance")
async def suppliers_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "SUPPLIERS", f, activity=True)


@router.get(
    "/warehouses", response_model=ReportResponse, summary="Warehouse utilisation and activity"
)
async def warehouses_report(
    f: ReportFilters = Depends(_filters),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.read"),
) -> ReportResponse:
    return await _run(db, current_user, "WAREHOUSES", f, activity=True)


@router.get(
    "/summary", response_model=ExecutiveSummaryReport, summary="Executive dashboard summary"
)
async def get_summary_report(
    db: AsyncSession = Depends(get_db), current_user: User = require("report.read")
) -> ExecutiveSummaryReport:
    org = current_user.organization_id
    today = date.today()

    async def count(model, *cond) -> int:  # noqa: ANN001, ANN002
        return (
            await db.execute(
                select(func.count()).select_from(model).where(model.organization_id == org, *cond)
            )
        ).scalar_one()

    units = (
        await db.execute(
            select(func.coalesce(func.sum(Inventory.quantity_on_hand), 0)).where(
                Inventory.organization_id == org
            )
        )
    ).scalar_one()
    return ExecutiveSummaryReport(
        total_products=await count(Product, Product.status == "ACTIVE"),
        total_inventory_units=Decimal(units),
        total_batches=await count(Batch),
        quarantined_batches=await count(Batch, Batch.quality_status == "QUARANTINED"),
        expired_batches=await count(
            Batch, Batch.expiry_date <= today, Batch.quantity_available > 0
        ),
        expiring_soon_30_days=await count(
            Batch,
            Batch.expiry_date > today,
            Batch.expiry_date <= today + timedelta(days=30),
            Batch.quantity_available > 0,
        ),
        open_compliance_incidents=await count(
            ComplianceIncident, ComplianceIncident.status.in_(("OPEN", "ASSIGNED"))
        ),
        open_temperature_excursions=await count(
            TemperatureExcursion, TemperatureExcursion.status.in_(("OPEN", "INVESTIGATING"))
        ),
        pending_approvals=await count(ApprovalRequest, ApprovalRequest.status == "PENDING"),
        active_suppliers=await count(
            Supplier, Supplier.status == "ACTIVE", Supplier.compliance_status == "APPROVED"
        ),
        open_purchase_orders=await count(
            PurchaseOrder,
            PurchaseOrder.status.in_(
                ("DRAFT", "PENDING_APPROVAL", "APPROVED", "PARTIALLY_RECEIVED")
            ),
        ),
    )


# ------------------------------------------------------------------ exports
def _job_read(job: ReportExport) -> ExportJobRead:
    out = ExportJobRead.model_validate(job)
    if job.status == "COMPLETED":
        out.download_url = f"/api/v1/reports/exports/{job.id}/download"
    return out


async def _enqueue(
    db: AsyncSession, user: User, report_type: str, file_format: str, f: ReportFilters
) -> ExportJobRead:
    permission = "audit.read" if report_type == "AUDIT" else "report.read"
    if permission not in user.permissions:
        from app.core.exceptions import PermissionDenied

        raise PermissionDenied(
            f"Exporting {report_type} requires '{permission}'.", code="INSUFFICIENT_PERMISSIONS"
        )
    job = ReportExport(
        organization_id=user.organization_id,
        report_type=report_type,
        file_format=file_format,
        filters=f.as_dict(),
        status="PENDING",
        requested_by=user.id,
    )
    db.add(job)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        action="REPORT_EXPORT_REQUESTED",
        entity_type="REPORT_EXPORT",
        entity_id=job.id,
        old_values=None,
        new_values={"report_type": report_type, "format": file_format, "filters": f.as_dict()},
    )
    await db.commit()
    await db.refresh(job)
    try:
        from app.workers.report_tasks import generate_report_export

        generate_report_export.apply_async(
            args=[str(job.id)], queue="q.pharma.reports", retry=False
        )
    except Exception:  # noqa: BLE001 - the periodic sweep re-queues PENDING jobs
        pass
    return _job_read(job)


@router.post(
    "/export",
    response_model=ExportJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request any report export",
)
async def export_report(
    payload: ExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.export"),
) -> ExportJobRead:
    f = _filters(
        payload.date_from,
        payload.date_to,
        payload.warehouse_id,
        payload.product_id,
        payload.supplier_id,
        payload.batch_id,
    )
    return await _enqueue(db, current_user, payload.report_type, payload.format, f)


async def _shortcut(
    db: AsyncSession, user: User, report_type: str, payload: ExportFormatOnly
) -> ExportJobRead:
    f = _filters(payload.date_from, payload.date_to, payload.warehouse_id)
    return await _enqueue(db, user, report_type, payload.format, f)


@router.post(
    "/inventory/export",
    response_model=ExportJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Export inventory",
)
async def export_inventory(
    payload: ExportFormatOnly = ExportFormatOnly(),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.export"),
) -> ExportJobRead:
    return await _shortcut(db, current_user, "INVENTORY", payload)


@router.post(
    "/compliance/export",
    response_model=ExportJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Export compliance",
)
async def export_compliance(
    payload: ExportFormatOnly = ExportFormatOnly(),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.export"),
) -> ExportJobRead:
    return await _shortcut(db, current_user, "COMPLIANCE", payload)


@router.post(
    "/audit/export",
    response_model=ExportJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Export audit trail",
)
async def export_audit(
    payload: ExportFormatOnly = ExportFormatOnly(),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.export"),
) -> ExportJobRead:
    return await _shortcut(db, current_user, "AUDIT", payload)


@router.get("/exports", response_model=list[ExportJobRead], summary="My organization's export jobs")
async def list_exports(
    db: AsyncSession = Depends(get_db), current_user: User = require("report.export")
) -> list[ExportJobRead]:
    jobs = (
        await db.execute(
            select(ReportExport)
            .where(ReportExport.organization_id == current_user.organization_id)
            .order_by(ReportExport.created_at.desc())
            .limit(100)
        )
    ).scalars()
    return [_job_read(j) for j in jobs]


@router.get("/exports/{export_id}", response_model=ExportJobRead, summary="Export job status")
async def get_export(
    export_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.export"),
) -> ExportJobRead:
    return _job_read(
        await get_owned(db, ReportExport, export_id, current_user.organization_id, label="Export")
    )


@router.get("/exports/{export_id}/download", summary="Download a completed export")
async def download_export(
    export_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("report.export"),
) -> Response:
    job = await get_owned(db, ReportExport, export_id, current_user.organization_id, label="Export")
    if job.status != "COMPLETED" or not job.object_key:
        raise DomainError(f"Export is {job.status}.", code="EXPORT_NOT_READY", status_code=409)
    from app.workers.report_tasks import CONTENT_TYPES

    data = get_object_bytes(settings.MINIO_BUCKET_REPORTS, job.object_key)
    filename = job.object_key.rsplit("/", 1)[-1]
    return Response(
        content=data,
        media_type=CONTENT_TYPES[job.file_format],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
