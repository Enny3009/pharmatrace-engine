import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.signature import ElectronicSignatureRead, SignatureMeaningEnum


class BatchReleaseRequest(BaseModel):
    reauth_password: str = Field(
        ..., min_length=1, description="Dual-Factor Argon2id Plaintext Password Re-authentication"
    )
    signature_meaning: SignatureMeaningEnum = Field(..., examples=["FINAL_RELEASE"])
    release_notes: str = Field(
        ...,
        min_length=5,
        max_length=500,
        examples=["Batch quality tests passed. Release authorized."],
    )


class BatchCreate(BaseModel):
    """Registers a batch master ahead of stock (e.g. advance shipping notice). Quantity starts at 0."""

    product_id: uuid.UUID
    supplier_id: uuid.UUID | None = None
    batch_number: str = Field(..., min_length=2, max_length=128)
    lot_number: str = Field(..., min_length=2, max_length=128)
    manufacturing_date: date
    expiry_date: date
    unit_cost: Decimal | None = Field(None, ge=0, decimal_places=2)
    currency: str | None = Field(None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def _dates(self) -> "BatchCreate":
        if self.expiry_date <= self.manufacturing_date:
            raise ValueError("The expiry date must be after the manufacturing date.")
        return self


class BatchUpdate(BaseModel):
    """Master-data corrections, allowed only while the batch is PENDING (before release)."""

    lot_number: str | None = Field(None, min_length=2, max_length=128)
    manufacturing_date: date | None = None
    expiry_date: date | None = None
    unit_cost: Decimal | None = Field(None, ge=0, decimal_places=2)
    currency: str | None = Field(None, min_length=3, max_length=3)
    reason: str = Field(
        ..., min_length=5, max_length=1000, description="Why the master data is corrected"
    )


class BatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    product_id: uuid.UUID
    supplier_id: uuid.UUID | None
    batch_number: str
    lot_number: str
    manufacturing_date: date
    expiry_date: date
    quantity_received: Decimal
    quantity_available: Decimal
    quantity_quarantined: Decimal
    quality_status: str
    release_status: str
    status_reason: str | None = None
    unit_cost: Decimal | None = None
    currency: str | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class BatchReleaseResponse(BaseModel):
    batch: BatchRead
    signature: ElectronicSignatureRead


class SignedBatchActionResponse(BaseModel):
    batch: BatchRead
    signature: ElectronicSignatureRead


class BatchGenealogy(BaseModel):
    """Full traceability record for a batch: where it came from, who touched it, where it is."""

    batch: BatchRead
    product: dict[str, Any]
    supplier: dict[str, Any] | None
    receipts: list[dict[str, Any]]
    inspections: list[dict[str, Any]]
    signatures: list[dict[str, Any]]
    current_locations: list[dict[str, Any]]
    movement_summary: dict[str, str]
    transfers: list[dict[str, Any]]
    excursions: list[dict[str, Any]]
