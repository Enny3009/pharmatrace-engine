import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReceiptStatusEnum(str, Enum):  # noqa: UP042
    PENDING = "PENDING"
    INSPECTED = "INSPECTED"
    ACCEPTED = "ACCEPTED"
    PARTIALLY_ACCEPTED = "PARTIALLY_ACCEPTED"
    REJECTED = "REJECTED"


class InspectionResultEnum(str, Enum):  # noqa: UP042
    PENDING = "PENDING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    CONDITIONAL = "CONDITIONAL"


class GoodsReceiptItemCreate(BaseModel):
    product_id: uuid.UUID
    storage_location_id: uuid.UUID
    quantity_received: Decimal = Field(..., gt=0, decimal_places=4, examples=[500.0000])


class GoodsReceiptItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    storage_location_id: uuid.UUID
    quantity_received: Decimal
    quantity_accepted: Decimal
    quantity_rejected: Decimal
    batch_id: uuid.UUID | None = None


class GoodsReceiptCreate(BaseModel):
    purchase_order_id: uuid.UUID
    warehouse_id: uuid.UUID
    receipt_number: str = Field(..., min_length=3, max_length=64, examples=["GR-2026-00441"])
    notes: str | None = Field(None, max_length=4000)
    items: list[GoodsReceiptItemCreate] = Field(..., min_length=1)


class POReceiptCreate(BaseModel):
    """Body for POST /purchase-orders/{id}/receipts (PO taken from the path)."""

    warehouse_id: uuid.UUID
    receipt_number: str = Field(..., min_length=3, max_length=64)
    notes: str | None = Field(None, max_length=4000)
    items: list[GoodsReceiptItemCreate] = Field(..., min_length=1)


class GoodsReceiptItemQuantity(BaseModel):
    item_id: uuid.UUID
    quantity: Decimal = Field(..., ge=0, decimal_places=4)


class GoodsReceiptUpdate(BaseModel):
    """Corrections allowed while the receipt is still PENDING (before inspection)."""

    notes: str | None = Field(None, max_length=4000)
    item_quantities: list[GoodsReceiptItemQuantity] | None = None


class BatchDetails(BaseModel):
    batch_number: str = Field(..., min_length=2, max_length=128, examples=["BATCH-SPK-2026-A1"])
    lot_number: str = Field(..., min_length=2, max_length=128, examples=["LOT-LONZA-992"])
    manufacturing_date: date
    expiry_date: date
    unit_cost: Decimal | None = Field(None, ge=0, decimal_places=2)

    @model_validator(mode="after")
    def _dates(self) -> "BatchDetails":
        if self.expiry_date <= self.manufacturing_date:
            raise ValueError("The expiry date must be after the manufacturing date.")
        return self


class AcceptReceiptRequest(BatchDetails):
    accepted_quantities: list[GoodsReceiptItemQuantity] | None = Field(
        None,
        description="Per-line accepted quantity for partial acceptance; omit to accept everything received.",
    )


class RejectReceiptRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=2000)


class InspectionCreate(BaseModel):
    """Inspect a goods receipt. PASSED + batch details accepts the receipt in one step."""

    result: InspectionResultEnum
    notes: str | None = Field(None, max_length=4000)
    batch_number: str | None = Field(None, min_length=2, max_length=128)
    lot_number: str | None = Field(None, min_length=2, max_length=128)
    manufacturing_date: date | None = None
    expiry_date: date | None = None

    def batch_details(self) -> BatchDetails | None:
        if self.batch_number and self.lot_number and self.manufacturing_date and self.expiry_date:
            return BatchDetails(
                batch_number=self.batch_number,
                lot_number=self.lot_number,
                manufacturing_date=self.manufacturing_date,
                expiry_date=self.expiry_date,
            )
        return None


class InspectionOpen(BaseModel):
    goods_receipt_id: uuid.UUID
    inspection_type: str = Field(
        "RECEIVING", max_length=32, examples=["RECEIVING", "VISUAL", "DOCUMENTATION"]
    )
    notes: str | None = Field(None, max_length=4000)


class InspectionUpdate(BaseModel):
    notes: str | None = Field(None, max_length=4000)
    inspection_type: str | None = Field(None, max_length=32)


class InspectionFail(BaseModel):
    reason: str = Field(..., min_length=3, max_length=2000)


class InspectionQuarantine(BaseModel):
    reason: str = Field(..., min_length=3, max_length=2000)


class InspectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    goods_receipt_id: uuid.UUID
    inspector_id: uuid.UUID
    result: InspectionResultEnum
    inspection_type: str
    notes: str | None
    batch_id: uuid.UUID | None = None
    inspected_at: datetime | None = None
    created_at: datetime


class GoodsReceiptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    purchase_order_id: uuid.UUID
    warehouse_id: uuid.UUID
    receipt_number: str
    status: ReceiptStatusEnum
    received_by: uuid.UUID
    received_at: datetime
    notes: str | None = None
    created_at: datetime
    updated_at: datetime
    items: list[GoodsReceiptItemRead] = []
    inspections: list[InspectionRead] = []
