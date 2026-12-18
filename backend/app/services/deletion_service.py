"""
Permanent deletion of master data that was never used.

GMP and 21 CFR Part 11 require that records with history are kept, so permanent deletion is
only for entries nothing refers to yet: a location created by mistake, a test product, a
duplicate supplier. Anything with history (stock, orders, deliveries, readings...) is refused
with the reason, and stays available to deactivate instead.

Several foreign keys would otherwise clean up silently (deleting a location cascades to its
temperature readings, deleting a supplier blanks it on batches, deleting a category blanks it
on products), so every check here is explicit rather than relying on the database to refuse.

The deletion itself is recorded in the audit ledger with a snapshot of the record, so the
audit trail still shows who removed what, and when.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.batch import Batch
from app.models.inventory import Inventory, StockMovement
from app.models.product import Product, ProductCategory
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.receipt import GoodsReceipt, GoodsReceiptItem
from app.models.supplier import Supplier
from app.models.temperature import TemperatureDevice, TemperatureExcursion, TemperatureRecord
from app.models.transfer import StockTransfer
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.common import BulkDeleteResult, DeletedItem, SkippedItem
from app.services.ledger_service import LedgerService

_KEEP = "Deactivate it instead: records with history must be kept."


async def _uses(
    db: AsyncSession, checks: Sequence[tuple[str, Any, ColumnElement[bool]]]
) -> list[str]:
    """Names of every kind of record that still refers to the entity."""
    found: list[str] = []
    for what, model, condition in checks:
        if (
            await db.execute(select(func.count()).select_from(model).where(condition))
        ).scalar_one():
            found.append(what)
    return found


def _reason(uses: list[str]) -> str:
    listed = ", ".join(uses[:-1]) + (" and " if len(uses) > 1 else "") + uses[-1]
    return f"Has {listed}. {_KEEP}"


@dataclass(frozen=True)
class Spec:
    """How to load, describe, check and snapshot one kind of record."""

    entity_type: str
    load: Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[Any | None]]
    label: Callable[[Any], str]
    blockers: Callable[[AsyncSession, Any], Awaitable[list[str]]]
    snapshot: Callable[[Any], dict[str, Any]]


async def bulk_delete(
    db: AsyncSession, actor: User, ids: Sequence[uuid.UUID], spec: Spec
) -> BulkDeleteResult:
    """Deletes every unused record in ``ids``; reports the rest with the reason. One transaction."""
    result = BulkDeleteResult(deleted=[], skipped=[])
    for obj_id in dict.fromkeys(ids):  # de-duplicated, order kept
        obj = await spec.load(db, actor.organization_id, obj_id)
        if obj is None:
            result.skipped.append(SkippedItem(id=obj_id, label=None, reason="Not found."))
            continue
        label = spec.label(obj)
        uses = await spec.blockers(db, obj)
        if uses:
            result.skipped.append(SkippedItem(id=obj_id, label=label, reason=_reason(uses)))
            continue
        await LedgerService.record(
            db,
            organization_id=actor.organization_id,
            user_id=actor.id,
            action=f"{spec.entity_type}_DELETED",
            entity_type=spec.entity_type,
            entity_id=obj.id,
            old_values=spec.snapshot(obj),
            new_values={"deleted": True},
            event_type=f"{spec.entity_type.lower()}.deleted",
        )
        await db.delete(obj)
        await db.flush()
        result.deleted.append(DeletedItem(id=obj_id, label=label))
    await db.commit()
    return result


def _tenant_loader(
    model: Any,
) -> Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[Any | None]]:
    async def load(db: AsyncSession, org_id: uuid.UUID, obj_id: uuid.UUID) -> Any | None:
        stmt = (
            select(model)
            .where(model.id == obj_id, model.organization_id == org_id)
            .with_for_update()
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    return load


# ------------------------------------------------------------------ products
async def _product_uses(db: AsyncSession, p: Product) -> list[str]:
    return await _uses(
        db,
        [
            ("batches", Batch, Batch.product_id == p.id),
            ("stock records", Inventory, Inventory.product_id == p.id),
            ("purchase orders", PurchaseOrderItem, PurchaseOrderItem.product_id == p.id),
            ("deliveries", GoodsReceiptItem, GoodsReceiptItem.product_id == p.id),
            ("stock movements", StockMovement, StockMovement.product_id == p.id),
            ("transfers", StockTransfer, StockTransfer.product_id == p.id),
        ],
    )


PRODUCT = Spec(
    entity_type="PRODUCT",
    load=_tenant_loader(Product),
    label=lambda p: f"{p.name} ({p.sku})",
    blockers=_product_uses,
    snapshot=lambda p: {"sku": p.sku, "name": p.name, "status": p.status},
)


# ------------------------------------------------------------------ categories
async def _category_uses(db: AsyncSession, c: ProductCategory) -> list[str]:
    # Any product, active or not: deleting would silently blank its category.
    return await _uses(db, [("products", Product, Product.category_id == c.id)])


CATEGORY = Spec(
    entity_type="PRODUCT_CATEGORY",
    load=_tenant_loader(ProductCategory),
    label=lambda c: c.name,
    blockers=_category_uses,
    snapshot=lambda c: {"name": c.name, "status": c.status},
)


# ------------------------------------------------------------------ suppliers
async def _supplier_uses(db: AsyncSession, s: Supplier) -> list[str]:
    return await _uses(
        db,
        [
            ("purchase orders", PurchaseOrder, PurchaseOrder.supplier_id == s.id),
            ("batches", Batch, Batch.supplier_id == s.id),
        ],
    )


SUPPLIER = Spec(
    entity_type="SUPPLIER",
    load=_tenant_loader(Supplier),
    label=lambda s: f"{s.name} ({s.supplier_code})",
    blockers=_supplier_uses,
    snapshot=lambda s: {
        "supplier_code": s.supplier_code,
        "name": s.name,
        "status": s.status,
        "compliance_status": s.compliance_status,
    },
)


# ------------------------------------------------------------------ storage locations
async def _location_uses(db: AsyncSession, loc: StorageLocation) -> list[str]:
    return await _uses(
        db,
        [
            ("stock records", Inventory, Inventory.storage_location_id == loc.id),
            ("deliveries", GoodsReceiptItem, GoodsReceiptItem.storage_location_id == loc.id),
            ("stock movements", StockMovement, StockMovement.storage_location_id == loc.id),
            (
                "transfers",
                StockTransfer,
                or_(
                    StockTransfer.source_location_id == loc.id,
                    StockTransfer.destination_location_id == loc.id,
                ),
            ),
            ("sensors", TemperatureDevice, TemperatureDevice.storage_location_id == loc.id),
            (
                "temperature readings",
                TemperatureRecord,
                TemperatureRecord.storage_location_id == loc.id,
            ),
            (
                "temperature excursions",
                TemperatureExcursion,
                TemperatureExcursion.storage_location_id == loc.id,
            ),
        ],
    )


async def _load_location(
    db: AsyncSession, org_id: uuid.UUID, loc_id: uuid.UUID
) -> StorageLocation | None:
    # Locations carry no organization_id: ownership comes from their warehouse.
    stmt = (
        select(StorageLocation)
        .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
        .where(StorageLocation.id == loc_id, Warehouse.organization_id == org_id)
        .with_for_update(of=StorageLocation)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


LOCATION = Spec(
    entity_type="STORAGE_LOCATION",
    load=_load_location,
    label=lambda loc: loc.code,
    blockers=_location_uses,
    snapshot=lambda loc: {
        "warehouse_id": loc.warehouse_id,
        "code": loc.code,
        "temperature_zone": loc.temperature_zone,
    },
)


# ------------------------------------------------------------------ warehouses
async def _warehouse_uses(db: AsyncSession, wh: Warehouse) -> list[str]:
    uses = await _uses(db, [("deliveries", GoodsReceipt, GoodsReceipt.warehouse_id == wh.id)])
    locations = (
        (await db.execute(select(StorageLocation).where(StorageLocation.warehouse_id == wh.id)))
        .scalars()
        .all()
    )
    for loc in locations:
        # Its locations go with it, so their history blocks it too.
        for what in await _location_uses(db, loc):
            if what not in uses:
                uses.append(what)
    return uses


WAREHOUSE = Spec(
    entity_type="WAREHOUSE",
    load=_tenant_loader(Warehouse),
    label=lambda wh: f"{wh.name} ({wh.code})",
    blockers=_warehouse_uses,
    snapshot=lambda wh: {"code": wh.code, "name": wh.name, "status": wh.status},
)
