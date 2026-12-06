import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class MovementTypeEnum(str, Enum):  # noqa: UP042
    RECEIPT = "RECEIPT"
    ISSUE = "ISSUE"
    TRANSFER = "TRANSFER"
    ADJUSTMENT = "ADJUSTMENT"
    RETURN = "RETURN"
    DAMAGE = "DAMAGE"
    EXPIRY = "EXPIRY"
    QUARANTINE = "QUARANTINE"
    RELEASE = "RELEASE"
    RECALL = "RECALL"
    WRITE_OFF = "WRITE_OFF"


class StockReturnRequest(BaseModel):
    """Returns previously issued stock to a location. Returned stock is re-checked by QA."""

    issue_movement_id: uuid.UUID = Field(
        ..., description="The ISSUE movement being (partially) reversed"
    )
    quantity: Decimal = Field(..., gt=0, decimal_places=4)
    storage_location_id: uuid.UUID | None = Field(
        None, description="Defaults to the original location"
    )
    reason: str = Field(..., min_length=5, max_length=500)


class WriteOffCategory(str, Enum):  # noqa: UP042
    DAMAGE = "DAMAGE"
    EXPIRY = "EXPIRY"
    RECALL = "RECALL"
    DESTRUCTION = "DESTRUCTION"


class StockWriteOffRequest(BaseModel):
    """Permanent removal of stock. Requires a 21 CFR Part 11 electronic signature."""

    inventory_id: uuid.UUID
    quantity: Decimal = Field(..., gt=0, decimal_places=4)
    category: WriteOffCategory
    reason: str = Field(..., min_length=5, max_length=1000)
    reauth_password: str = Field(..., min_length=1)
    expected_version: int | None = Field(None, ge=1)


class InventorySummary(BaseModel):
    total_products: int
    total_units_on_hand: Decimal
    total_units_available: Decimal
    total_units_quarantined: Decimal
    low_stock_products: int
    # Low products with no stock at all: they have no rows in the stock list, so name them.
    low_stock_without_stock: list[str] = []
    expired_batches: int
    expiring_batches_30_days: int
    quarantined_batches: int
    warehouse_totals: list[dict[str, str]]


class StockIssueRequest(BaseModel):
    inventory_id: uuid.UUID
    quantity: Decimal = Field(..., gt=0, decimal_places=4, examples=[250.0000])
    reference_type: str = Field(
        ...,
        examples=["BATCH_ALLOCATION"],
        description="Reasoning category (BATCH_ALLOCATION, DISPATCH, CLINICAL_TRIAL)",
    )
    reference_id: uuid.UUID = Field(..., description="ID of the work order or dispatch requisition")
    reason: str = Field(
        ..., min_length=5, max_length=500, examples=["Formulation release for Vaccine Lot 2026-B"]
    )
    expected_version: int | None = Field(
        None,
        ge=1,
        description=(
            "Optimistic concurrency guard: the inventory `version` the client last read. "
            "If the row has changed since, the request fails with 409 CONCURRENCY_CONFLICT."
        ),
    )


class FEFOAllocationItem(BaseModel):
    inventory_id: uuid.UUID
    batch_id: uuid.UUID
    batch_number: str
    lot_number: str
    expiry_date: date
    storage_location_id: uuid.UUID
    storage_location_code: str
    quantity_available: Decimal
    allocated_quantity: Decimal


class FEFOResponse(BaseModel):
    product_id: uuid.UUID
    requested_quantity: Decimal
    total_allocated: Decimal
    fully_allocated: bool
    allocations: list[FEFOAllocationItem]


class InventoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    storage_location_id: uuid.UUID
    quantity_on_hand: Decimal
    quantity_reserved: Decimal
    quantity_available: Decimal
    quantity_damaged: Decimal
    quantity_quarantined: Decimal
    version: int
    created_at: datetime
    updated_at: datetime


class StockMovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    inventory_id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID
    storage_location_id: uuid.UUID
    movement_type: MovementTypeEnum
    quantity: Decimal
    reference_type: str
    reference_id: uuid.UUID
    reason: str
    performed_by: uuid.UUID
    created_at: datetime
