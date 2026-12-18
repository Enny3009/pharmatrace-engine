"""Small data builders shared across integration tests."""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.models.batch import Batch
from app.models.inventory import Inventory
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.warehouse import StorageLocation, Warehouse
from tests.conftest import TestingSessionLocal


@dataclass
class StockFixture:
    warehouse_id: uuid.UUID
    location_id: uuid.UUID
    second_location_id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    inventory_id: uuid.UUID


def _suffix() -> str:
    return uuid.uuid4().hex[:6].upper()


async def make_stock(
    org_id: uuid.UUID,
    *,
    quantity: Decimal = Decimal("100.0000"),
    quality_status: str = "APPROVED",
    release_status: str = "RELEASED",
    expiry_date: date | None = None,
    temperature_zone: str = "REFRIGERATED_2_8C",
) -> StockFixture:
    async with TestingSessionLocal() as session:
        wh = Warehouse(organization_id=org_id, code=f"WH-{_suffix()}", name="Test Warehouse")
        session.add(wh)
        await session.flush()

        locs = [
            StorageLocation(
                warehouse_id=wh.id,
                code=f"LOC-{_suffix()}",
                zone="Z1",
                shelf="S1",
                bin=f"B{i}",
                temperature_zone=temperature_zone,
                capacity=Decimal("10000.00"),
            )
            for i in (1, 2)
        ]
        prod = Product(
            organization_id=org_id,
            sku=f"SKU-{_suffix()}",
            name="Test Vial 10mL",
            dosage_form="VIAL",
            storage_type=temperature_zone,
            min_temperature=Decimal("2.00"),
            max_temperature=Decimal("8.00"),
            reorder_level=Decimal("10.0000"),
        )
        session.add_all([*locs, prod])
        await session.flush()

        batch = Batch(
            organization_id=org_id,
            product_id=prod.id,
            batch_number=f"B-{_suffix()}",
            lot_number=f"LOT-{_suffix()}",
            manufacturing_date=date.today() - timedelta(days=30),
            expiry_date=expiry_date or date.today() + timedelta(days=365),
            quantity_received=quantity,
            quantity_available=quantity,
            quality_status=quality_status,
            release_status=release_status,
        )
        session.add(batch)
        await session.flush()

        inv = Inventory(
            organization_id=org_id,
            product_id=prod.id,
            batch_id=batch.id,
            storage_location_id=locs[0].id,
            quantity_on_hand=quantity,
            quantity_reserved=Decimal("0.0000"),
            quantity_available=quantity,
            quantity_damaged=Decimal("0.0000"),
            quantity_quarantined=Decimal("0.0000"),
        )
        session.add(inv)
        await session.commit()

        return StockFixture(
            warehouse_id=wh.id,
            location_id=locs[0].id,
            second_location_id=locs[1].id,
            product_id=prod.id,
            batch_id=batch.id,
            inventory_id=inv.id,
        )


async def make_supplier(org_id: uuid.UUID, compliance_status: str = "APPROVED") -> uuid.UUID:
    async with TestingSessionLocal() as session:
        sup = Supplier(
            organization_id=org_id,
            supplier_code=f"SUP-{_suffix()}",
            name="Qualified API Supplier",
            compliance_status=compliance_status,
        )
        session.add(sup)
        await session.commit()
        return sup.id


def issue_payload(
    inventory_id: uuid.UUID, quantity: str = "10", **extra: object
) -> dict[str, object]:
    return {
        "inventory_id": str(inventory_id),
        "quantity": quantity,
        "reference_type": "DISPATCH",
        "reference_id": str(uuid.uuid4()),
        "reason": "Dispatch to hospital pharmacy",
        **extra,
    }
