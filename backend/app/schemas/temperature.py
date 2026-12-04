import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TemperatureDeviceCreate(BaseModel):
    storage_location_id: uuid.UUID
    device_identifier: str = Field(..., min_length=3, max_length=128, examples=["IOT-TEMP-SENS-01"])
    name: str | None = Field(None, max_length=255)
    api_key: str | None = Field(
        None,
        min_length=24,
        max_length=128,
        description="Optional: supply your own secret, otherwise a strong one is generated and returned once.",
    )
    min_temperature: Decimal = Field(..., decimal_places=2, examples=[2.00])
    max_temperature: Decimal = Field(..., decimal_places=2, examples=[8.00])

    @model_validator(mode="after")
    def _bounds(self) -> "TemperatureDeviceCreate":
        if self.min_temperature >= self.max_temperature:
            raise ValueError("The minimum temperature must be below the maximum temperature.")
        return self


class TemperatureDeviceUpdate(BaseModel):
    name: str | None = Field(None, max_length=255)
    storage_location_id: uuid.UUID | None = None
    min_temperature: Decimal | None = None
    max_temperature: Decimal | None = None
    rotate_api_key: bool = Field(
        False, description="Issue a new API key (returned once); the old one stops working"
    )


class TemperatureDeviceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    storage_location_id: uuid.UUID
    device_identifier: str
    name: str | None = None
    status: str
    min_temperature: Decimal
    max_temperature: Decimal
    last_reading: Decimal | None = None
    last_seen_at: datetime | None


class TemperatureDeviceWithSecret(TemperatureDeviceRead):
    api_key: str | None = Field(None, description="Shown only once, at creation or rotation")


class TemperatureIngestRequest(BaseModel):
    """Sensor payload. Authenticate with the X-Device-API-Key header (preferred) or ``api_key``."""

    device_identifier: str = Field(..., alias="device_identifier")
    api_key: str | None = None
    temperature: Decimal = Field(..., decimal_places=2, examples=[5.20])
    unit: Literal["C", "F"] = "C"
    timestamp: datetime | None = Field(
        None, description="Reading time at the sensor (defaults to now)"
    )


class ManualTemperatureReading(BaseModel):
    storage_location_id: uuid.UUID
    temperature: Decimal = Field(..., decimal_places=2)
    unit: Literal["C", "F"] = "C"
    recorded_at: datetime | None = None
    notes: str | None = Field(None, max_length=1000)


class TemperatureRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    storage_location_id: uuid.UUID
    device_id: uuid.UUID | None
    temperature: Decimal
    unit: str
    source: str
    status: str
    recorded_by: uuid.UUID | None = None
    recorded_at: datetime


class TemperatureExcursionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    storage_location_id: uuid.UUID
    temperature_record_id: uuid.UUID | None = None
    observed_temperature: Decimal
    allowed_minimum: Decimal
    allowed_maximum: Decimal
    started_at: datetime
    ended_at: datetime | None
    duration_seconds: int
    severity: str
    status: str
    investigation_notes: str | None = None
    resolved_by: uuid.UUID | None = None
    resolved_at: datetime | None = None


class ExcursionInvestigate(BaseModel):
    notes: str = Field(..., min_length=5, max_length=4000)


class ExcursionUpdate(BaseModel):
    investigation_notes: str | None = Field(None, max_length=8000)
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None


class ExcursionResolve(BaseModel):
    resolution: str = Field(..., min_length=5, max_length=4000)
    product_impact: Literal["NO_IMPACT", "QUARANTINE_MAINTAINED", "DESTROY"] = Field(
        ..., description="Outcome of the stability assessment for stock held at the location"
    )
