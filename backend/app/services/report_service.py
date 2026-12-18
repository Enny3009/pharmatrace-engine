"""
Operational and compliance reports.

Each report is a function returning ``list[dict]`` rows (flat, JSON/CSV/XLSX friendly) so the same
code backs the JSON endpoints and the asynchronous export worker.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Float, Numeric, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLedger
from app.models.batch import Batch
from app.models.compliance import ComplianceIncident
from app.models.inventory import Inventory, StockMovement
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.receipt import GoodsReceipt
from app.models.supplier import Supplier
from app.models.temperature import TemperatureExcursion, TemperatureRecord
from app.models.warehouse import StorageLocation, Warehouse

MAX_ROWS = 50_000


@dataclass
class ReportFilters:
    date_from: date | None = None
    date_to: date | None = None
    warehouse_id: uuid.UUID | None = None
    product_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {k: (str(v) if v is not None else None) for k, v in self.__dict__.items()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReportFilters":
        def _d(v: Any) -> date | None:
            return date.fromisoformat(v) if v else None

        def _u(v: Any) -> uuid.UUID | None:
            return uuid.UUID(v) if v else None

        return cls(
            date_from=_d(data.get("date_from")),
            date_to=_d(data.get("date_to")),
            warehouse_id=_u(data.get("warehouse_id")),
            product_id=_u(data.get("product_id")),
            supplier_id=_u(data.get("supplier_id")),
            batch_id=_u(data.get("batch_id")),
        )


def _s(value: Any) -> Any:
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _rows(result: Any) -> list[dict[str, Any]]:
    return [{k: _s(v) for k, v in row._mapping.items()} for row in result]


def _date_range(column: Any, f: ReportFilters) -> list[Any]:
    conds = []
    if f.date_from:
        conds.append(func.date(column) >= f.date_from)
    if f.date_to:
        conds.append(func.date(column) <= f.date_to)
    return conds


async def inventory_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    stmt = (
        select(
            Product.sku,
            Product.name.label("product"),
            Batch.batch_number,
            Batch.lot_number,
            Batch.expiry_date,
            Batch.quality_status,
            Batch.release_status,
            Warehouse.code.label("warehouse"),
            StorageLocation.code.label("location"),
            StorageLocation.temperature_zone,
            Inventory.quantity_on_hand,
            Inventory.quantity_reserved,
            Inventory.quantity_available,
            Inventory.quantity_quarantined,
            Inventory.quantity_damaged,
        )
        .join(Product, Product.id == Inventory.product_id)
        .join(Batch, Batch.id == Inventory.batch_id)
        .join(StorageLocation, StorageLocation.id == Inventory.storage_location_id)
        .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
        .where(Inventory.organization_id == org, Inventory.quantity_on_hand > 0)
    )
    if f.warehouse_id:
        stmt = stmt.where(Warehouse.id == f.warehouse_id)
    if f.product_id:
        stmt = stmt.where(Product.id == f.product_id)
    if f.batch_id:
        stmt = stmt.where(Batch.id == f.batch_id)
    if f.supplier_id:
        stmt = stmt.where(Batch.supplier_id == f.supplier_id)
    return _rows(await db.execute(stmt.order_by(Product.sku, Batch.expiry_date).limit(MAX_ROWS)))


async def stock_movements_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    stmt = (
        select(
            StockMovement.created_at,
            StockMovement.movement_type,
            StockMovement.quantity,
            Product.sku,
            Batch.batch_number,
            Warehouse.code.label("warehouse"),
            StorageLocation.code.label("location"),
            StockMovement.reference_type,
            StockMovement.reference_id,
            StockMovement.reason,
            StockMovement.performed_by,
        )
        .join(Product, Product.id == StockMovement.product_id)
        .join(Batch, Batch.id == StockMovement.batch_id)
        .join(StorageLocation, StorageLocation.id == StockMovement.storage_location_id)
        .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
        .where(StockMovement.organization_id == org, *_date_range(StockMovement.created_at, f))
    )
    if f.warehouse_id:
        stmt = stmt.where(Warehouse.id == f.warehouse_id)
    if f.product_id:
        stmt = stmt.where(Product.id == f.product_id)
    if f.batch_id:
        stmt = stmt.where(Batch.id == f.batch_id)
    return _rows(await db.execute(stmt.order_by(StockMovement.created_at.desc()).limit(MAX_ROWS)))


async def expiry_report(db: AsyncSession, org: uuid.UUID, f: ReportFilters) -> list[dict[str, Any]]:
    today = date.today()
    days = Batch.expiry_date - today
    bucket = case(
        (Batch.expiry_date <= today, "EXPIRED"),
        (days <= 7, "0-7_DAYS"),
        (days <= 30, "8-30_DAYS"),
        (days <= 60, "31-60_DAYS"),
        (days <= 90, "61-90_DAYS"),
        else_=">90_DAYS",
    )
    stock = func.coalesce(func.sum(Inventory.quantity_on_hand), 0)
    stmt = (
        select(
            Product.sku,
            Product.name.label("product"),
            Batch.batch_number,
            Batch.lot_number,
            Batch.expiry_date,
            days.label("days_to_expiry"),
            bucket.label("expiry_bucket"),
            Batch.quality_status,
            stock.label("quantity_on_hand"),
        )
        .join(Product, Product.id == Batch.product_id)
        .join(Inventory, Inventory.batch_id == Batch.id)
        .where(Batch.organization_id == org)
        .group_by(Product.sku, Product.name, Batch.id)
        .having(stock > 0)
    )
    if f.product_id:
        stmt = stmt.where(Product.id == f.product_id)
    if f.supplier_id:
        stmt = stmt.where(Batch.supplier_id == f.supplier_id)
    if f.date_to:
        stmt = stmt.where(Batch.expiry_date <= f.date_to)
    return _rows(await db.execute(stmt.order_by(Batch.expiry_date).limit(MAX_ROWS)))


async def temperature_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    readings = (
        select(
            TemperatureRecord.storage_location_id.label("loc"),
            func.count().label("readings"),
            func.sum(case((TemperatureRecord.status == "EXCURSION", 1), else_=0)).label(
                "out_of_range"
            ),
            func.min(TemperatureRecord.temperature).label("min_temp"),
            func.max(TemperatureRecord.temperature).label("max_temp"),
            func.avg(TemperatureRecord.temperature).label("avg_temp"),
        )
        .where(
            TemperatureRecord.organization_id == org, *_date_range(TemperatureRecord.recorded_at, f)
        )
        .group_by(TemperatureRecord.storage_location_id)
        .subquery()
    )
    excursions = (
        select(
            TemperatureExcursion.storage_location_id.label("loc"),
            func.count().label("excursions"),
            func.sum(case((TemperatureExcursion.severity == "CRITICAL", 1), else_=0)).label(
                "critical_excursions"
            ),
            func.max(TemperatureExcursion.duration_seconds).label("longest_excursion_seconds"),
        )
        .where(
            TemperatureExcursion.organization_id == org,
            *_date_range(TemperatureExcursion.started_at, f),
        )
        .group_by(TemperatureExcursion.storage_location_id)
        .subquery()
    )
    adherence = case(
        (
            readings.c.readings > 0,
            100.0 * (1 - cast(readings.c.out_of_range, Float) / readings.c.readings),
        ),
        else_=None,
    )
    stmt = (
        select(
            Warehouse.code.label("warehouse"),
            StorageLocation.code.label("location"),
            StorageLocation.temperature_zone,
            func.coalesce(readings.c.readings, 0).label("readings"),
            func.coalesce(readings.c.out_of_range, 0).label("out_of_range_readings"),
            func.round(cast(adherence, Numeric), 2).label("adherence_percent"),
            readings.c.min_temp,
            readings.c.max_temp,
            func.round(cast(readings.c.avg_temp, Numeric), 2).label("avg_temp"),
            func.coalesce(excursions.c.excursions, 0).label("excursions"),
            func.coalesce(excursions.c.critical_excursions, 0).label("critical_excursions"),
            excursions.c.longest_excursion_seconds,
        )
        .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
        .outerjoin(readings, readings.c.loc == StorageLocation.id)
        .outerjoin(excursions, excursions.c.loc == StorageLocation.id)
        .where(Warehouse.organization_id == org)
    )
    if f.warehouse_id:
        stmt = stmt.where(Warehouse.id == f.warehouse_id)
    return _rows(await db.execute(stmt.order_by(Warehouse.code, StorageLocation.code)))


async def compliance_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    hours = (
        func.extract("epoch", ComplianceIncident.resolved_at - ComplianceIncident.created_at) / 3600
    )
    stmt = (
        select(
            ComplianceIncident.incident_type,
            ComplianceIncident.severity,
            func.count().label("total"),
            func.sum(case((ComplianceIncident.status.in_(("OPEN", "ASSIGNED")), 1), else_=0)).label(
                "unresolved"
            ),
            func.sum(
                case((ComplianceIncident.status.in_(("RESOLVED", "CLOSED")), 1), else_=0)
            ).label("resolved"),
            func.round(cast(func.avg(hours), Numeric), 2).label("avg_resolution_hours"),
        )
        .where(
            ComplianceIncident.organization_id == org,
            *_date_range(ComplianceIncident.created_at, f),
        )
        .group_by(ComplianceIncident.incident_type, ComplianceIncident.severity)
    )
    return _rows(
        await db.execute(
            stmt.order_by(ComplianceIncident.incident_type, ComplianceIncident.severity)
        )
    )


async def purchase_orders_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    lines = (
        select(
            PurchaseOrderItem.purchase_order_id.label("po_id"),
            func.sum(PurchaseOrderItem.ordered_quantity).label("ordered_units"),
            func.sum(PurchaseOrderItem.received_quantity).label("received_units"),
        )
        .group_by(PurchaseOrderItem.purchase_order_id)
        .subquery()
    )
    stmt = (
        select(
            PurchaseOrder.po_number,
            PurchaseOrder.status,
            Supplier.supplier_code,
            Supplier.name.label("supplier"),
            PurchaseOrder.order_date,
            PurchaseOrder.expected_delivery_date,
            PurchaseOrder.currency,
            PurchaseOrder.total,
            lines.c.ordered_units,
            lines.c.received_units,
            PurchaseOrder.approved_at,
        )
        .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
        .join(lines, lines.c.po_id == PurchaseOrder.id)
        .where(PurchaseOrder.organization_id == org, *_date_range(PurchaseOrder.created_at, f))
    )
    if f.supplier_id:
        stmt = stmt.where(Supplier.id == f.supplier_id)
    return _rows(await db.execute(stmt.order_by(PurchaseOrder.created_at.desc()).limit(MAX_ROWS)))


async def suppliers_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    po = (
        select(
            PurchaseOrder.supplier_id.label("sid"),
            func.count().label("purchase_orders"),
            func.coalesce(func.sum(PurchaseOrder.total), 0).label("total_value"),
        )
        .where(
            PurchaseOrder.organization_id == org,
            PurchaseOrder.status != "CANCELLED",
            *_date_range(PurchaseOrder.created_at, f),
        )
        .group_by(PurchaseOrder.supplier_id)
        .subquery()
    )
    gr = (
        select(
            PurchaseOrder.supplier_id.label("sid"),
            func.count(GoodsReceipt.id).label("receipts"),
            func.sum(case((GoodsReceipt.status == "REJECTED", 1), else_=0)).label(
                "rejected_receipts"
            ),
        )
        .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.purchase_order_id)
        .where(GoodsReceipt.organization_id == org, *_date_range(GoodsReceipt.received_at, f))
        .group_by(PurchaseOrder.supplier_id)
        .subquery()
    )
    stmt = (
        select(
            Supplier.supplier_code,
            Supplier.name,
            Supplier.status,
            Supplier.compliance_status,
            func.coalesce(po.c.purchase_orders, 0).label("purchase_orders"),
            func.coalesce(po.c.total_value, 0).label("total_value"),
            func.coalesce(gr.c.receipts, 0).label("receipts"),
            func.coalesce(gr.c.rejected_receipts, 0).label("rejected_receipts"),
        )
        .outerjoin(po, po.c.sid == Supplier.id)
        .outerjoin(gr, gr.c.sid == Supplier.id)
        .where(Supplier.organization_id == org)
    )
    if f.supplier_id:
        stmt = stmt.where(Supplier.id == f.supplier_id)
    return _rows(await db.execute(stmt.order_by(Supplier.name)))


async def warehouses_report(
    db: AsyncSession, org: uuid.UUID, f: ReportFilters
) -> list[dict[str, Any]]:
    stock = (
        select(
            StorageLocation.warehouse_id.label("wid"),
            func.count(func.distinct(StorageLocation.id)).label("locations"),
            func.coalesce(func.sum(Inventory.quantity_on_hand), 0).label("units_on_hand"),
            func.coalesce(func.sum(Inventory.quantity_quarantined), 0).label("units_quarantined"),
        )
        .outerjoin(Inventory, Inventory.storage_location_id == StorageLocation.id)
        .group_by(StorageLocation.warehouse_id)
        .subquery()
    )
    moves = (
        select(StorageLocation.warehouse_id.label("wid"), func.count().label("movements"))
        .join(StockMovement, StockMovement.storage_location_id == StorageLocation.id)
        .where(StockMovement.organization_id == org, *_date_range(StockMovement.created_at, f))
        .group_by(StorageLocation.warehouse_id)
        .subquery()
    )
    exc = (
        select(StorageLocation.warehouse_id.label("wid"), func.count().label("excursions"))
        .join(TemperatureExcursion, TemperatureExcursion.storage_location_id == StorageLocation.id)
        .where(
            TemperatureExcursion.organization_id == org,
            *_date_range(TemperatureExcursion.started_at, f),
        )
        .group_by(StorageLocation.warehouse_id)
        .subquery()
    )
    stmt = (
        select(
            Warehouse.code,
            Warehouse.name,
            Warehouse.status,
            func.coalesce(stock.c.locations, 0).label("locations"),
            func.coalesce(stock.c.units_on_hand, 0).label("units_on_hand"),
            func.coalesce(stock.c.units_quarantined, 0).label("units_quarantined"),
            func.coalesce(moves.c.movements, 0).label("movements"),
            func.coalesce(exc.c.excursions, 0).label("excursions"),
        )
        .outerjoin(stock, stock.c.wid == Warehouse.id)
        .outerjoin(moves, moves.c.wid == Warehouse.id)
        .outerjoin(exc, exc.c.wid == Warehouse.id)
        .where(Warehouse.organization_id == org)
    )
    if f.warehouse_id:
        stmt = stmt.where(Warehouse.id == f.warehouse_id)
    return _rows(await db.execute(stmt.order_by(Warehouse.code)))


async def audit_report(db: AsyncSession, org: uuid.UUID, f: ReportFilters) -> list[dict[str, Any]]:
    stmt = select(
        AuditLedger.id,
        AuditLedger.created_at,
        AuditLedger.user_id,
        AuditLedger.action,
        AuditLedger.entity_type,
        AuditLedger.entity_id,
        AuditLedger.request_id,
        AuditLedger.ip_address,
        AuditLedger.previous_hash,
        AuditLedger.current_hash,
    ).where(AuditLedger.organization_id == org, *_date_range(AuditLedger.created_at, f))
    return _rows(await db.execute(stmt.order_by(AuditLedger.id).limit(MAX_ROWS)))


REPORTS: dict[
    str, Callable[[AsyncSession, uuid.UUID, ReportFilters], Awaitable[list[dict[str, Any]]]]
] = {
    "INVENTORY": inventory_report,
    "STOCK_MOVEMENTS": stock_movements_report,
    "EXPIRY": expiry_report,
    "TEMPERATURE": temperature_report,
    "COMPLIANCE": compliance_report,
    "PURCHASE_ORDERS": purchase_orders_report,
    "SUPPLIERS": suppliers_report,
    "WAREHOUSES": warehouses_report,
    "AUDIT": audit_report,
}


def default_period(f: ReportFilters) -> ReportFilters:
    """Activity reports default to the last 30 days when no range is given."""
    if f.date_from is None and f.date_to is None:
        f.date_from = (datetime.now(UTC) - timedelta(days=30)).date()
    return f


__all__ = ["REPORTS", "ReportFilters", "default_period"]
