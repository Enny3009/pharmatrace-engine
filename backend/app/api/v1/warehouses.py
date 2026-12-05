"""Warehouses and storage locations. Deactivation is blocked while stock is still on hand."""

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.common import PageParams, apply_update, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest, ResourceNotFound
from app.models.inventory import Inventory, StockMovement
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.common import BulkDeleteRequest, BulkDeleteResult, PaginatedResponse
from app.schemas.inventory import InventoryRead, StockMovementRead
from app.schemas.warehouse import (
    StorageLocationCreate,
    StorageLocationRead,
    StorageLocationUpdate,
    WarehouseCreate,
    WarehouseRead,
    WarehouseUpdate,
)
from app.services import deletion_service
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/warehouses", tags=["Warehouses & Locations"])
locations_router = APIRouter(prefix="/locations", tags=["Warehouses & Locations"])


async def _warehouse(
    db: AsyncSession, org_id: uuid.UUID, wh_id: uuid.UUID, *, lock: bool = False
) -> Warehouse:
    return await get_owned(
        db,
        Warehouse,
        wh_id,
        org_id,
        label="Warehouse",
        lock=lock,
        options=[selectinload(Warehouse.storage_locations)],
    )


async def _location(
    db: AsyncSession, org_id: uuid.UUID, loc_id: uuid.UUID, *, lock: bool = False
) -> StorageLocation:
    stmt = (
        select(StorageLocation)
        .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
        .where(StorageLocation.id == loc_id, Warehouse.organization_id == org_id)
    )
    if lock:
        stmt = stmt.with_for_update(of=StorageLocation)
    loc = (await db.execute(stmt)).scalar_one_or_none()
    if loc is None:
        raise ResourceNotFound("Storage location not found.")
    return loc


async def _reload_wh(db: AsyncSession, wh_id: uuid.UUID) -> Warehouse:
    return (
        await db.execute(
            select(Warehouse)
            .where(Warehouse.id == wh_id)
            .options(selectinload(Warehouse.storage_locations))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _check_manager(db: AsyncSession, org_id: uuid.UUID, manager_id: uuid.UUID | None) -> None:
    if manager_id is not None:
        await get_owned(db, User, manager_id, org_id, label="Manager user")


# ------------------------------------------------------------------ warehouses
@router.post(
    "",
    response_model=WarehouseRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create warehouse",
)
async def create_warehouse(
    payload: WarehouseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> Warehouse:
    code = payload.code.strip().upper()
    clash = (
        await db.execute(
            select(Warehouse.id).where(
                Warehouse.organization_id == current_user.organization_id, Warehouse.code == code
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(
            f"Warehouse code '{code}' already exists.", code="WAREHOUSE_CODE_TAKEN"
        )
    await _check_manager(db, current_user.organization_id, payload.manager_id)

    data = payload.model_dump(exclude={"code", "name"})
    warehouse = Warehouse(
        organization_id=current_user.organization_id,
        code=code,
        name=payload.name.strip(),
        status="ACTIVE",
        **data,
    )
    db.add(warehouse)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="WAREHOUSE_CREATED",
        entity_type="WAREHOUSE",
        entity_id=warehouse.id,
        old_values=None,
        new_values={"code": code, "name": warehouse.name, **data},
        event_type="warehouse.created",
    )
    await db.commit()
    return await _reload_wh(db, warehouse.id)


@router.get("", response_model=PaginatedResponse[WarehouseRead], summary="List warehouses")
async def list_warehouses(
    status_filter: str | None = Query(
        "ACTIVE", alias="status", description="ACTIVE, INACTIVE or ALL"
    ),
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.read"),
) -> PaginatedResponse[WarehouseRead]:
    stmt = (
        select(Warehouse)
        .where(Warehouse.organization_id == current_user.organization_id)
        .options(selectinload(Warehouse.storage_locations))
    )
    if status_filter and status_filter.upper() != "ALL":
        stmt = stmt.where(Warehouse.status == status_filter.upper())
    return await paginate(
        db,
        stmt,
        params,
        WarehouseRead,
        sortable={"code": Warehouse.code, "name": Warehouse.name},
        default_sort=Warehouse.code,
    )


@router.get("/{warehouse_id}", response_model=WarehouseRead, summary="Get warehouse")
async def get_warehouse(
    warehouse_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.read"),
) -> Warehouse:
    return await _warehouse(db, current_user.organization_id, warehouse_id)


@router.patch("/{warehouse_id}", response_model=WarehouseRead, summary="Update warehouse")
async def update_warehouse(
    warehouse_id: uuid.UUID,
    payload: WarehouseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> Warehouse:
    warehouse = await _warehouse(db, current_user.organization_id, warehouse_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    await _check_manager(db, current_user.organization_id, changes.get("manager_id"))
    await apply_update(
        db,
        warehouse,
        changes,
        actor=current_user,
        action="WAREHOUSE_UPDATED",
        entity_type="WAREHOUSE",
    )
    await db.commit()
    return await _reload_wh(db, warehouse.id)


async def _on_hand(db: AsyncSession, *conditions) -> Decimal:  # noqa: ANN002
    return (
        await db.execute(
            select(func.coalesce(func.sum(Inventory.quantity_on_hand), 0)).where(*conditions)
        )
    ).scalar_one()


@router.delete(
    "/{warehouse_id}", response_model=WarehouseRead, summary="Deactivate warehouse (soft delete)"
)
async def deactivate_warehouse(
    warehouse_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> Warehouse:
    warehouse = await _warehouse(db, current_user.organization_id, warehouse_id, lock=True)
    stock = await _on_hand(
        db,
        Inventory.storage_location_id.in_(
            select(StorageLocation.id).where(StorageLocation.warehouse_id == warehouse.id)
        ),
    )
    if stock > 0:
        raise DomainError(
            "Warehouse still holds stock; transfer it out first.",
            code="WAREHOUSE_NOT_EMPTY",
            details={"quantity_on_hand": str(stock)},
            status_code=409,
        )
    if warehouse.status == "INACTIVE":
        raise DomainError("Warehouse is already inactive.", code="NO_CHANGE", status_code=409)
    await apply_update(
        db,
        warehouse,
        {"status": "INACTIVE"},
        actor=current_user,
        action="WAREHOUSE_DEACTIVATED",
        entity_type="WAREHOUSE",
    )
    await db.commit()
    return await _reload_wh(db, warehouse.id)


@router.post(
    "/{warehouse_id}/reactivate", response_model=WarehouseRead, summary="Reactivate warehouse"
)
async def reactivate_warehouse(
    warehouse_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> Warehouse:
    warehouse = await _warehouse(db, current_user.organization_id, warehouse_id, lock=True)
    if warehouse.status == "ACTIVE":
        raise DomainError("Warehouse is already active.", code="NO_CHANGE", status_code=409)
    await apply_update(
        db,
        warehouse,
        {"status": "ACTIVE"},
        actor=current_user,
        action="WAREHOUSE_REACTIVATED",
        entity_type="WAREHOUSE",
    )
    await db.commit()
    return await _reload_wh(db, warehouse.id)


@router.get(
    "/{warehouse_id}/inventory",
    response_model=PaginatedResponse[InventoryRead],
    summary="Warehouse inventory",
)
async def warehouse_inventory(
    warehouse_id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[InventoryRead]:
    await _warehouse(db, current_user.organization_id, warehouse_id)
    stmt = (
        select(Inventory)
        .join(StorageLocation, StorageLocation.id == Inventory.storage_location_id)
        .where(
            Inventory.organization_id == current_user.organization_id,
            StorageLocation.warehouse_id == warehouse_id,
        )
    )
    return await paginate(
        db,
        stmt,
        params,
        InventoryRead,
        sortable={"quantity_available": Inventory.quantity_available},
        default_sort=Inventory.created_at,
    )


@router.get(
    "/{warehouse_id}/movements",
    response_model=PaginatedResponse[StockMovementRead],
    summary="Warehouse stock movements",
)
async def warehouse_movements(
    warehouse_id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[StockMovementRead]:
    await _warehouse(db, current_user.organization_id, warehouse_id)
    stmt = (
        select(StockMovement)
        .join(StorageLocation, StorageLocation.id == StockMovement.storage_location_id)
        .where(
            StockMovement.organization_id == current_user.organization_id,
            StorageLocation.warehouse_id == warehouse_id,
        )
    )
    return await paginate(
        db,
        stmt,
        params,
        StockMovementRead,
        sortable={"created_at": StockMovement.created_at},
        default_sort=StockMovement.created_at,
    )


@router.post(
    "/{warehouse_id}/locations",
    response_model=StorageLocationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add storage location",
)
async def create_storage_location(
    warehouse_id: uuid.UUID,
    payload: StorageLocationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> StorageLocation:
    warehouse = await _warehouse(db, current_user.organization_id, warehouse_id)
    if warehouse.status != "ACTIVE":
        raise DomainError(
            "Cannot add locations to an inactive warehouse.",
            code="WAREHOUSE_INACTIVE",
            status_code=409,
        )
    code = payload.code.strip().upper()
    clash = (
        await db.execute(
            select(StorageLocation.id).where(
                StorageLocation.warehouse_id == warehouse.id, StorageLocation.code == code
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(
            f"Location code '{code}' already exists in this warehouse.", code="LOCATION_CODE_TAKEN"
        )
    location = StorageLocation(
        warehouse_id=warehouse.id,
        code=code,
        name=payload.name,
        zone=payload.zone.strip().upper(),
        shelf=payload.shelf.strip().upper(),
        bin=payload.bin.strip().upper(),
        temperature_zone=payload.temperature_zone.value,
        capacity=payload.capacity,
        status="ACTIVE",
    )
    db.add(location)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="STORAGE_LOCATION_CREATED",
        entity_type="STORAGE_LOCATION",
        entity_id=location.id,
        old_values=None,
        new_values={
            "warehouse_id": warehouse.id,
            "code": code,
            "temperature_zone": location.temperature_zone,
        },
    )
    await db.commit()
    await db.refresh(location)
    return location


@router.get(
    "/{warehouse_id}/locations",
    response_model=list[StorageLocationRead],
    summary="List storage locations",
)
async def list_warehouse_locations(
    warehouse_id: uuid.UUID,
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.read"),
) -> list[StorageLocation]:
    await _warehouse(db, current_user.organization_id, warehouse_id)
    stmt = select(StorageLocation).where(StorageLocation.warehouse_id == warehouse_id)
    if not include_inactive:
        stmt = stmt.where(StorageLocation.status == "ACTIVE")
    return list((await db.execute(stmt.order_by(StorageLocation.code))).scalars())


# ------------------------------------------------------------------ locations
@locations_router.get(
    "/{location_id}", response_model=StorageLocationRead, summary="Get storage location"
)
async def get_location(
    location_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.read"),
) -> StorageLocation:
    return await _location(db, current_user.organization_id, location_id)


@locations_router.patch(
    "/{location_id}", response_model=StorageLocationRead, summary="Update storage location"
)
async def update_location(
    location_id: uuid.UUID,
    payload: StorageLocationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> StorageLocation:
    location = await _location(db, current_user.organization_id, location_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    if "temperature_zone" in changes and changes["temperature_zone"] is not None:
        changes["temperature_zone"] = changes["temperature_zone"].value
        if changes["temperature_zone"] != location.temperature_zone:
            stock = await _on_hand(db, Inventory.storage_location_id == location.id)
            if stock > 0:
                raise DomainError(
                    "Cannot change the temperature zone of a location that holds stock.",
                    code="LOCATION_NOT_EMPTY",
                    details={"quantity_on_hand": str(stock)},
                    status_code=409,
                )
    await apply_update(
        db,
        location,
        changes,
        actor=current_user,
        action="STORAGE_LOCATION_UPDATED",
        entity_type="STORAGE_LOCATION",
    )
    await db.commit()
    await db.refresh(location)
    return location


@locations_router.delete(
    "/{location_id}", response_model=StorageLocationRead, summary="Deactivate storage location"
)
async def deactivate_location(
    location_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> StorageLocation:
    location = await _location(db, current_user.organization_id, location_id, lock=True)
    stock = await _on_hand(db, Inventory.storage_location_id == location.id)
    if stock > 0:
        raise DomainError(
            "Location still holds stock; move it first.",
            code="LOCATION_NOT_EMPTY",
            details={"quantity_on_hand": str(stock)},
            status_code=409,
        )
    if location.status == "INACTIVE":
        raise DomainError("Location is already inactive.", code="NO_CHANGE", status_code=409)
    await apply_update(
        db,
        location,
        {"status": "INACTIVE"},
        actor=current_user,
        action="STORAGE_LOCATION_DEACTIVATED",
        entity_type="STORAGE_LOCATION",
    )
    await db.commit()
    await db.refresh(location)
    return location


@locations_router.post(
    "/{location_id}/reactivate",
    response_model=StorageLocationRead,
    summary="Reactivate storage location",
)
async def reactivate_location(
    location_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> StorageLocation:
    location = await _location(db, current_user.organization_id, location_id, lock=True)
    if location.status == "ACTIVE":
        raise DomainError("Location is already active.", code="NO_CHANGE", status_code=409)
    warehouse = await db.get(Warehouse, location.warehouse_id)
    if warehouse is not None and warehouse.status != "ACTIVE":
        raise DomainError(
            f"The warehouse '{warehouse.name}' is inactive. Reactivate the warehouse first.",
            code="WAREHOUSE_INACTIVE",
            status_code=409,
        )
    await apply_update(
        db,
        location,
        {"status": "ACTIVE"},
        actor=current_user,
        action="STORAGE_LOCATION_REACTIVATED",
        entity_type="STORAGE_LOCATION",
    )
    await db.commit()
    await db.refresh(location)
    return location


@locations_router.get(
    "/{location_id}/inventory",
    response_model=list[InventoryRead],
    summary="Inventory held in a storage location",
)
async def location_inventory(
    location_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> list[Inventory]:
    await _location(db, current_user.organization_id, location_id)
    return list(
        (
            await db.execute(
                select(Inventory).where(
                    Inventory.storage_location_id == location_id, Inventory.quantity_on_hand > 0
                )
            )
        ).scalars()
    )


@router.post(
    "/delete",
    response_model=BulkDeleteResult,
    summary="Delete unused warehouses permanently",
    description="Deletes each warehouse that nothing refers to yet. Anything with history is "
    "skipped with the reason (deactivate it instead). Recorded in the audit ledger.",
)
async def delete_warehouses(
    payload: BulkDeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> BulkDeleteResult:
    return await deletion_service.bulk_delete(
        db, current_user, payload.ids, deletion_service.WAREHOUSE
    )


@router.post(
    "/locations/delete",
    response_model=BulkDeleteResult,
    summary="Delete unused storage locations permanently",
    description="Deletes each storage location that nothing refers to yet. Anything with history is "
    "skipped with the reason (deactivate it instead). Recorded in the audit ledger.",
)
async def delete_locations(
    payload: BulkDeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("warehouse.manage"),
) -> BulkDeleteResult:
    return await deletion_service.bulk_delete(
        db, current_user, payload.ids, deletion_service.LOCATION
    )
