"""
Cold-chain monitoring.

Every reading (IoT device or manual) goes through ``evaluate_reading``:

* within bounds  -> NORMAL record; any OPEN/INVESTIGATING excursion at the location gets an
  ``ended_at`` (the investigation itself stays open until a human resolves it);
* out of bounds  -> EXCURSION record; opens or extends the location's excursion;
* critical delta or a breach lasting the tolerance (the TEMPERATURE_THRESHOLD rule; built-in
  5 °C / 15 min when no rule is on) -> every batch held in
  the location is quarantined (stock moved to ``quantity_quarantined``), one compliance incident
  is opened per excursion, and a ``temperature.excursion`` event is queued for notifications.
"""

import hashlib
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationFailed, DomainError
from app.core.state_machine import allowed_transitions
from app.models.batch import Batch
from app.models.compliance import ComplianceIncident
from app.models.inventory import Inventory
from app.models.temperature import TemperatureDevice, TemperatureExcursion, TemperatureRecord
from app.models.warehouse import StorageLocation
from app.services.batch_service import BatchService
from app.services.ledger_service import LedgerService
from app.services.rule_service import RuleService

ZONE_THRESHOLDS: dict[str, tuple[Decimal, Decimal]] = {
    "AMBIENT_15_25C": (Decimal("15.00"), Decimal("25.00")),
    "REFRIGERATED_2_8C": (Decimal("2.00"), Decimal("8.00")),
    "FROZEN_MINUS_20C": (Decimal("-25.00"), Decimal("-15.00")),
    "ULTRA_LOW_MINUS_80C": (Decimal("-85.00"), Decimal("-70.00")),
    "CRYO_LN2": (Decimal("-196.00"), Decimal("-150.00")),
}
# Built-in limits; an enabled TEMPERATURE_THRESHOLD rule replaces them per organization.
CRITICAL_DELTA = Decimal("5.00")
QUARANTINE_AFTER_SECONDS = 900
WARNING_MARGIN = Decimal("0.50")


def to_celsius(value: Decimal, unit: str) -> Decimal:
    if unit.upper() == "F":
        return ((value - Decimal("32")) * Decimal("5") / Decimal("9")).quantize(Decimal("0.01"))
    return value


def _num(value: object) -> str:
    """2.00 -> "2", 14.10 -> "14.1": readable numbers in notes people will read."""
    return f"{Decimal(str(value)).normalize():f}"


async def cold_chain_limits(db: AsyncSession, organization_id: uuid.UUID) -> tuple[Decimal, int]:
    """(critical delta in °C, seconds out of range before quarantine) in force for the org."""
    rule = await RuleService.effective(db, organization_id, "TEMPERATURE_THRESHOLD")
    config = rule.config if rule else {}
    delta = Decimal(str(config.get("critical_delta_c", CRITICAL_DELTA)))
    seconds = int(config.get("tolerance_minutes", QUARANTINE_AFTER_SECONDS // 60)) * 60
    return delta, seconds


class ExcursionService:
    @staticmethod
    def hash_api_key(api_key: str) -> str:
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()

    @staticmethod
    def bounds_for(
        location: StorageLocation, device: TemperatureDevice | None
    ) -> tuple[Decimal, Decimal]:
        if location.temperature_zone in ZONE_THRESHOLDS:
            return ZONE_THRESHOLDS[location.temperature_zone]
        if device is not None:
            return device.min_temperature, device.max_temperature
        raise DomainError(
            "No temperature limits configured for this location.", code="NO_THRESHOLDS"
        )

    @classmethod
    async def process_temperature_reading(
        cls,
        db: AsyncSession,
        device_identifier: str,
        api_key: str,
        temperature: Decimal,
        *,
        unit: str = "C",
        recorded_at: datetime | None = None,
    ) -> TemperatureRecord:
        """Device ingestion: authenticate by API key (only its SHA-256 is stored), then evaluate."""
        device = (
            await db.execute(
                select(TemperatureDevice)
                .where(TemperatureDevice.device_identifier == device_identifier)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if device is None or device.api_key_hash != cls.hash_api_key(api_key):
            raise AuthenticationFailed(
                "Invalid IoT sensor credentials.", code="INVALID_DEVICE_CREDENTIALS"
            )
        if device.status != "ACTIVE":
            raise AuthenticationFailed(
                "Device is deactivated.", code="DEVICE_INACTIVE", status_code=403
            )

        celsius = to_celsius(temperature, unit)
        device.last_seen_at = datetime.now(UTC)
        device.last_reading = celsius
        location = (
            await db.execute(
                select(StorageLocation).where(StorageLocation.id == device.storage_location_id)
            )
        ).scalar_one()
        return await cls.evaluate_reading(
            db,
            organization_id=device.organization_id,
            location=location,
            device=device,
            temperature=celsius,
            recorded_at=recorded_at,
            source="DEVICE",
            recorded_by=None,
        )

    @classmethod
    async def evaluate_reading(
        cls,
        db: AsyncSession,
        *,
        organization_id: uuid.UUID,
        location: StorageLocation,
        device: TemperatureDevice | None,
        temperature: Decimal,
        recorded_at: datetime | None,
        source: str,
        recorded_by: uuid.UUID | None,
    ) -> TemperatureRecord:
        now = recorded_at or datetime.now(UTC)
        lo, hi = cls.bounds_for(location, device)
        breach = temperature < lo or temperature > hi
        near_limit = not breach and (
            temperature - lo < WARNING_MARGIN or hi - temperature < WARNING_MARGIN
        )

        record = TemperatureRecord(
            organization_id=organization_id,
            storage_location_id=location.id,
            device_id=device.id if device else None,
            temperature=temperature,
            unit="C",
            source=source,
            recorded_by=recorded_by,
            status="EXCURSION" if breach else ("WARNING" if near_limit else "NORMAL"),
            recorded_at=now,
        )
        db.add(record)
        await db.flush()

        excursion = (
            await db.execute(
                select(TemperatureExcursion)
                .where(
                    TemperatureExcursion.storage_location_id == location.id,
                    TemperatureExcursion.status.in_(("OPEN", "INVESTIGATING")),
                    TemperatureExcursion.ended_at.is_(None),
                )
                .order_by(TemperatureExcursion.started_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()

        if not breach:
            if excursion is not None:
                excursion.ended_at = now
                excursion.duration_seconds = int((now - excursion.started_at).total_seconds())
                await LedgerService.record(
                    db,
                    organization_id=organization_id,
                    user_id=recorded_by,
                    action="TEMPERATURE_EXCURSION_ENDED",
                    entity_type="TEMPERATURE_EXCURSION",
                    entity_id=excursion.id,
                    old_values={"ended_at": None},
                    new_values={
                        "ended_at": now,
                        "duration_seconds": excursion.duration_seconds,
                        "reading": temperature,
                    },
                    event_type="temperature.excursion_ended",
                )
            return record

        delta = max(lo - temperature, temperature - hi)
        critical_delta, quarantine_after = await cold_chain_limits(db, organization_id)
        severity = "CRITICAL" if delta >= critical_delta else "HIGH"
        if excursion is None:
            excursion = TemperatureExcursion(
                organization_id=organization_id,
                storage_location_id=location.id,
                temperature_record_id=record.id,
                observed_temperature=temperature,
                allowed_minimum=lo,
                allowed_maximum=hi,
                started_at=now,
                duration_seconds=0,
                severity=severity,
                status="OPEN",
            )
            db.add(excursion)
            await db.flush()
            await LedgerService.record(
                db,
                organization_id=organization_id,
                user_id=recorded_by,
                action="TEMPERATURE_EXCURSION_OPENED",
                entity_type="TEMPERATURE_EXCURSION",
                entity_id=excursion.id,
                old_values=None,
                new_values={
                    "location_code": location.code,
                    "temperature": temperature,
                    "allowed": [lo, hi],
                    "severity": severity,
                    "source": source,
                },
                event_type="temperature.excursion_detected",
            )
        else:
            excursion.duration_seconds = int((now - excursion.started_at).total_seconds())
            # Keep the worst reading of the episode.
            if abs(temperature - (lo + hi) / 2) > abs(
                excursion.observed_temperature - (lo + hi) / 2
            ):
                excursion.observed_temperature = temperature
            if severity == "CRITICAL":
                excursion.severity = "CRITICAL"

        if delta >= critical_delta or excursion.duration_seconds >= quarantine_after:
            await cls.quarantine_location(db, organization_id, location, excursion, temperature)
        return record

    @staticmethod
    async def quarantine_location(
        db: AsyncSession,
        organization_id: uuid.UUID,
        location: StorageLocation,
        excursion: TemperatureExcursion,
        temperature: Decimal,
    ) -> list[str]:
        batch_ids = (
            (
                await db.execute(
                    select(Inventory.batch_id)
                    .where(
                        Inventory.storage_location_id == location.id, Inventory.quantity_on_hand > 0
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        quarantined: list[str] = []
        for batch_id in batch_ids:
            batch = (await db.execute(select(Batch).where(Batch.id == batch_id))).scalar_one()
            if "QUARANTINED" not in allowed_transitions("BATCH", batch.quality_status):
                continue
            # System-initiated (actor None): recorded as automated in the audit trail.
            await BatchService.quarantine(
                db,
                organization_id,
                batch.id,
                actor_id=None,
                reason=(
                    f"Automatic cold-chain quarantine: {_num(temperature)} °C at {location.code} "
                    f"(allowed {_num(excursion.allowed_minimum)} to {_num(excursion.allowed_maximum)} °C)."
                ),
            )
            quarantined.append(batch.batch_number)

        incident = (
            await db.execute(
                select(ComplianceIncident).where(
                    ComplianceIncident.reference_type == "TEMPERATURE_EXCURSION",
                    ComplianceIncident.reference_id == excursion.id,
                )
            )
        ).scalar_one_or_none()
        if incident is None:
            incident = ComplianceIncident(
                organization_id=organization_id,
                incident_type="TEMPERATURE_EXCURSION",
                severity=excursion.severity,
                reference_type="TEMPERATURE_EXCURSION",
                reference_id=excursion.id,
                description=(
                    f"Cold-chain excursion at location {location.code}: {temperature} °C "
                    f"(allowed {excursion.allowed_minimum} to {excursion.allowed_maximum} °C). "
                    f"Batches quarantined: {', '.join(quarantined) or 'none (empty location)'}."
                ),
                status="OPEN",
            )
            db.add(incident)
            await db.flush()
            await LedgerService.record(
                db,
                organization_id=organization_id,
                user_id=None,
                action="COMPLIANCE_INCIDENT_OPENED",
                entity_type="COMPLIANCE_INCIDENT",
                entity_id=incident.id,
                old_values=None,
                new_values={
                    "incident_type": "TEMPERATURE_EXCURSION",
                    "severity": excursion.severity,
                    "excursion_id": excursion.id,
                    "location_id": location.id,
                    "location_code": location.code,
                    "temperature": temperature,
                    "quarantined_batches": quarantined,
                },
                event_type="temperature.excursion",
            )
        elif excursion.severity == "CRITICAL" and incident.severity != "CRITICAL":
            incident.severity = "CRITICAL"
        return quarantined
