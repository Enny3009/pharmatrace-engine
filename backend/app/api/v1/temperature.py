"""Cold-chain IoT devices, readings and excursion investigations."""

import secrets
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import (
    AuthenticationFailed,
    DomainError,
    DuplicateRequest,
    ResourceNotFound,
)
from app.core.state_machine import transition
from app.models.temperature import TemperatureDevice, TemperatureExcursion, TemperatureRecord
from app.models.user import User
from app.models.warehouse import StorageLocation, Warehouse
from app.schemas.common import PaginatedResponse
from app.schemas.temperature import (
    ExcursionInvestigate,
    ExcursionResolve,
    ExcursionUpdate,
    ManualTemperatureReading,
    TemperatureDeviceCreate,
    TemperatureDeviceRead,
    TemperatureDeviceUpdate,
    TemperatureDeviceWithSecret,
    TemperatureExcursionRead,
    TemperatureIngestRequest,
    TemperatureRecordRead,
)
from app.services.excursion_service import ExcursionService, to_celsius
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/temperature", tags=["Cold-Chain IoT & Temperature Excursions"])


async def _location(db: AsyncSession, org_id: uuid.UUID, location_id: uuid.UUID) -> StorageLocation:
    loc = (
        await db.execute(
            select(StorageLocation)
            .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
            .where(StorageLocation.id == location_id, Warehouse.organization_id == org_id)
        )
    ).scalar_one_or_none()
    if loc is None:
        raise ResourceNotFound("Storage location not found.")
    return loc


def _with_secret(device: TemperatureDevice, secret: str | None) -> TemperatureDeviceWithSecret:
    out = TemperatureDeviceWithSecret.model_validate(device)
    out.api_key = secret
    return out


# ------------------------------------------------------------------ devices
@router.post(
    "/devices",
    response_model=TemperatureDeviceWithSecret,
    status_code=status.HTTP_201_CREATED,
    summary="Register a monitoring device (API key shown once)",
)
async def create_temperature_device(
    payload: TemperatureDeviceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.manage"),
) -> TemperatureDeviceWithSecret:
    identifier = payload.device_identifier.strip()
    clash = (
        await db.execute(
            select(TemperatureDevice.id).where(TemperatureDevice.device_identifier == identifier)
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(
            f"Device identifier '{identifier}' is already registered.", code="DEVICE_EXISTS"
        )
    await _location(db, current_user.organization_id, payload.storage_location_id)
    secret = payload.api_key or f"ptd_{secrets.token_urlsafe(32)}"
    device = TemperatureDevice(
        organization_id=current_user.organization_id,
        storage_location_id=payload.storage_location_id,
        device_identifier=identifier,
        name=payload.name,
        status="ACTIVE",
        api_key_hash=ExcursionService.hash_api_key(secret),
        min_temperature=payload.min_temperature,
        max_temperature=payload.max_temperature,
    )
    db.add(device)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="TEMPERATURE_DEVICE_REGISTERED",
        entity_type="TEMPERATURE_DEVICE",
        entity_id=device.id,
        old_values=None,
        new_values={
            "device_identifier": identifier,
            "storage_location_id": payload.storage_location_id,
        },
    )
    await db.commit()
    await db.refresh(device)
    return _with_secret(device, None if payload.api_key else secret)


@router.get("/devices", response_model=list[TemperatureDeviceRead], summary="List devices")
async def list_devices(
    status_filter: str | None = Query(None, alias="status"),
    location_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> list[TemperatureDevice]:
    stmt = select(TemperatureDevice).where(
        TemperatureDevice.organization_id == current_user.organization_id
    )
    if status_filter:
        stmt = stmt.where(TemperatureDevice.status == status_filter.upper())
    if location_id:
        stmt = stmt.where(TemperatureDevice.storage_location_id == location_id)
    return list((await db.execute(stmt.order_by(TemperatureDevice.device_identifier))).scalars())


@router.get("/devices/{device_id}", response_model=TemperatureDeviceRead, summary="Get device")
async def get_device(
    device_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> TemperatureDevice:
    return await get_owned(
        db, TemperatureDevice, device_id, current_user.organization_id, label="Device"
    )


@router.patch(
    "/devices/{device_id}",
    response_model=TemperatureDeviceWithSecret,
    summary="Update device / rotate key",
)
async def update_device(
    device_id: uuid.UUID,
    payload: TemperatureDeviceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.manage"),
) -> TemperatureDeviceWithSecret:
    device = await get_owned(
        db, TemperatureDevice, device_id, current_user.organization_id, label="Device", lock=True
    )
    changes = payload.model_dump(exclude_unset=True, exclude={"rotate_api_key"})
    if changes.get("storage_location_id"):
        await _location(db, current_user.organization_id, changes["storage_location_id"])
    lo = changes.get("min_temperature", device.min_temperature)
    hi = changes.get("max_temperature", device.max_temperature)
    if lo >= hi:
        raise DomainError(
            "The minimum temperature must be below the maximum temperature.",
            code="INVALID_TEMPERATURE_RANGE",
        )
    old = {k: getattr(device, k) for k in changes}
    for key, value in changes.items():
        setattr(device, key, value)
    secret = None
    if payload.rotate_api_key:
        secret = f"ptd_{secrets.token_urlsafe(32)}"
        device.api_key_hash = ExcursionService.hash_api_key(secret)
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="TEMPERATURE_DEVICE_UPDATED",
        entity_type="TEMPERATURE_DEVICE",
        entity_id=device.id,
        old_values=old,
        new_values={**changes, "api_key_rotated": payload.rotate_api_key},
    )
    await db.commit()
    await db.refresh(device)
    return _with_secret(device, secret)


@router.delete(
    "/devices/{device_id}", response_model=TemperatureDeviceRead, summary="Deactivate device"
)
async def deactivate_device(
    device_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.manage"),
) -> TemperatureDevice:
    device = await get_owned(
        db, TemperatureDevice, device_id, current_user.organization_id, label="Device", lock=True
    )
    if device.status == "INACTIVE":
        raise DomainError("Device is already inactive.", code="NO_CHANGE", status_code=409)
    device.status = "INACTIVE"
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="TEMPERATURE_DEVICE_DEACTIVATED",
        entity_type="TEMPERATURE_DEVICE",
        entity_id=device.id,
        old_values={"status": "ACTIVE"},
        new_values={"status": "INACTIVE"},
    )
    await db.commit()
    await db.refresh(device)
    return device


# ------------------------------------------------------------------ readings
@router.post(
    "/ingest",
    response_model=TemperatureRecordRead,
    status_code=status.HTTP_200_OK,
    summary="Sensor ingestion (X-Device-API-Key header)",
)
async def ingest_temperature(
    payload: TemperatureIngestRequest,
    x_device_api_key: str | None = Header(None, alias="X-Device-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> TemperatureRecord:
    api_key = x_device_api_key or payload.api_key
    if not api_key:
        raise AuthenticationFailed("Missing device API key.", code="MISSING_DEVICE_CREDENTIALS")
    record = await ExcursionService.process_temperature_reading(
        db=db,
        device_identifier=payload.device_identifier,
        api_key=api_key,
        temperature=payload.temperature,
        unit=payload.unit,
        recorded_at=payload.timestamp,
    )
    await db.commit()
    await db.refresh(record)
    return record


@router.post(
    "/records",
    response_model=TemperatureRecordRead,
    status_code=status.HTTP_201_CREATED,
    summary="Record a manual reading (same excursion rules as devices)",
)
async def record_manual_reading(
    payload: ManualTemperatureReading,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.manage"),
) -> TemperatureRecord:
    location = await _location(db, current_user.organization_id, payload.storage_location_id)
    record = await ExcursionService.evaluate_reading(
        db,
        organization_id=current_user.organization_id,
        location=location,
        device=None,
        temperature=to_celsius(payload.temperature, payload.unit),
        recorded_at=payload.recorded_at,
        source="MANUAL",
        recorded_by=current_user.id,
    )
    await db.commit()
    await db.refresh(record)
    return record


@router.get(
    "/records",
    response_model=PaginatedResponse[TemperatureRecordRead],
    summary="List temperature records",
)
async def list_temperature_records(
    warehouse_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    date_from: date | None = None,
    date_to: date | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> PaginatedResponse[TemperatureRecordRead]:
    stmt = select(TemperatureRecord).where(
        TemperatureRecord.organization_id == current_user.organization_id
    )
    if warehouse_id:
        stmt = stmt.join(
            StorageLocation, StorageLocation.id == TemperatureRecord.storage_location_id
        ).where(StorageLocation.warehouse_id == warehouse_id)
    if location_id:
        stmt = stmt.where(TemperatureRecord.storage_location_id == location_id)
    if device_id:
        stmt = stmt.where(TemperatureRecord.device_id == device_id)
    if status_filter:
        stmt = stmt.where(TemperatureRecord.status == status_filter.upper())
    if date_from:
        stmt = stmt.where(func.date(TemperatureRecord.recorded_at) >= date_from)
    if date_to:
        stmt = stmt.where(func.date(TemperatureRecord.recorded_at) <= date_to)
    return await paginate(
        db,
        stmt,
        params,
        TemperatureRecordRead,
        sortable={"recorded_at": TemperatureRecord.recorded_at},
        default_sort=TemperatureRecord.recorded_at,
    )


@router.get("/records/{record_id}", response_model=TemperatureRecordRead, summary="Get reading")
async def get_record(
    record_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> TemperatureRecord:
    return await get_owned(
        db, TemperatureRecord, record_id, current_user.organization_id, label="Temperature record"
    )


# ------------------------------------------------------------------ excursions
@router.get(
    "/excursions",
    response_model=PaginatedResponse[TemperatureExcursionRead],
    summary="List excursions",
)
async def list_temperature_excursions(
    status_filter: str | None = Query(None, alias="status"),
    severity: str | None = None,
    location_id: uuid.UUID | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> PaginatedResponse[TemperatureExcursionRead]:
    stmt = select(TemperatureExcursion).where(
        TemperatureExcursion.organization_id == current_user.organization_id
    )
    if status_filter:
        # Comma-separated, so the dashboard can link to everything still open (OPEN,INVESTIGATING).
        stmt = stmt.where(
            TemperatureExcursion.status.in_([s.strip().upper() for s in status_filter.split(",")])
        )
    if severity:
        stmt = stmt.where(TemperatureExcursion.severity == severity.upper())
    if location_id:
        stmt = stmt.where(TemperatureExcursion.storage_location_id == location_id)
    return await paginate(
        db,
        stmt,
        params,
        TemperatureExcursionRead,
        sortable={"started_at": TemperatureExcursion.started_at},
        default_sort=TemperatureExcursion.started_at,
    )


async def _excursion(
    db: AsyncSession, user: User, excursion_id: uuid.UUID, *, lock: bool = False
) -> TemperatureExcursion:
    return await get_owned(
        db, TemperatureExcursion, excursion_id, user.organization_id, label="Excursion", lock=lock
    )


@router.get(
    "/excursions/{excursion_id}", response_model=TemperatureExcursionRead, summary="Get excursion"
)
async def get_excursion(
    excursion_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> TemperatureExcursion:
    return await _excursion(db, current_user, excursion_id)


@router.get(
    "/excursions/{excursion_id}/records",
    response_model=list[TemperatureRecordRead],
    summary="Readings recorded during the excursion",
)
async def excursion_records(
    excursion_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.read"),
) -> list[TemperatureRecord]:
    excursion = await _excursion(db, current_user, excursion_id)
    stmt = select(TemperatureRecord).where(
        TemperatureRecord.storage_location_id == excursion.storage_location_id,
        TemperatureRecord.recorded_at >= excursion.started_at,
    )
    if excursion.ended_at:
        stmt = stmt.where(TemperatureRecord.recorded_at <= excursion.ended_at)
    return list((await db.execute(stmt.order_by(TemperatureRecord.recorded_at))).scalars())


async def _excursion_change(
    db: AsyncSession,
    user: User,
    excursion: TemperatureExcursion,
    action: str,
    old: dict,
    new: dict,
    event: str | None = None,
) -> TemperatureExcursion:
    await LedgerService.record(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        action=action,
        entity_type="TEMPERATURE_EXCURSION",
        entity_id=excursion.id,
        old_values=old,
        new_values=new,
        event_type=event,
    )
    await db.commit()
    await db.refresh(excursion)
    return excursion


@router.post(
    "/excursions/{excursion_id}/investigate",
    response_model=TemperatureExcursionRead,
    summary="Begin investigation",
)
async def investigate_excursion(
    excursion_id: uuid.UUID,
    payload: ExcursionInvestigate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.excursion.resolve"),
) -> TemperatureExcursion:
    excursion = await _excursion(db, current_user, excursion_id, lock=True)
    previous = transition("TEMPERATURE_EXCURSION", excursion, "INVESTIGATING")
    excursion.investigation_notes = payload.notes
    return await _excursion_change(
        db,
        current_user,
        excursion,
        "TEMPERATURE_EXCURSION_INVESTIGATING",
        {"status": previous},
        {"status": excursion.status, "notes": payload.notes},
    )


@router.patch(
    "/excursions/{excursion_id}",
    response_model=TemperatureExcursionRead,
    summary="Update investigation",
)
async def update_excursion(
    excursion_id: uuid.UUID,
    payload: ExcursionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.excursion.resolve"),
) -> TemperatureExcursion:
    excursion = await _excursion(db, current_user, excursion_id, lock=True)
    if excursion.status == "CLOSED":
        raise DomainError(
            "Closed excursions are immutable.", code="EXCURSION_CLOSED", status_code=409
        )
    changes = payload.model_dump(exclude_unset=True)
    old = {k: getattr(excursion, k) for k in changes}
    for key, value in changes.items():
        setattr(excursion, key, value)
    return await _excursion_change(
        db, current_user, excursion, "TEMPERATURE_EXCURSION_UPDATED", old, changes
    )


@router.post(
    "/excursions/{excursion_id}/resolve",
    response_model=TemperatureExcursionRead,
    summary="Resolve excursion",
)
async def resolve_excursion(
    excursion_id: uuid.UUID,
    payload: ExcursionResolve,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.excursion.resolve"),
) -> TemperatureExcursion:
    excursion = await _excursion(db, current_user, excursion_id, lock=True)
    if excursion.ended_at is None:
        raise DomainError(
            "The location is still out of range, so the excursion is ongoing. Once a reading "
            "back inside the range is recorded (by the sensor or as a manual reading), it can "
            "be resolved.",
            code="EXCURSION_ONGOING",
            status_code=409,
        )
    previous = transition("TEMPERATURE_EXCURSION", excursion, "RESOLVED")
    excursion.resolved_by = current_user.id
    excursion.resolved_at = datetime.now(UTC)
    excursion.investigation_notes = (
        f"{excursion.investigation_notes or ''}\nResolution ({payload.product_impact}): {payload.resolution}"
    ).strip()
    return await _excursion_change(
        db,
        current_user,
        excursion,
        "TEMPERATURE_EXCURSION_RESOLVED",
        {"status": previous},
        {
            "status": "RESOLVED",
            "product_impact": payload.product_impact,
            "resolution": payload.resolution,
        },
        "temperature.excursion_resolved",
    )


@router.post(
    "/excursions/{excursion_id}/close",
    response_model=TemperatureExcursionRead,
    summary="Close resolved excursion",
)
async def close_excursion(
    excursion_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("temperature.excursion.resolve"),
) -> TemperatureExcursion:
    excursion = await _excursion(db, current_user, excursion_id, lock=True)
    if excursion.resolved_by == current_user.id:
        from app.core.exceptions import SeparationOfDutiesViolation

        raise SeparationOfDutiesViolation("The resolver cannot also close (verify) the excursion.")
    previous = transition("TEMPERATURE_EXCURSION", excursion, "CLOSED")
    return await _excursion_change(
        db,
        current_user,
        excursion,
        "TEMPERATURE_EXCURSION_CLOSED",
        {"status": previous},
        {"status": "CLOSED"},
    )
