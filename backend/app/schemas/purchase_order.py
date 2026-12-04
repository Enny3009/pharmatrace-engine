import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, computed_field


class POStatusEnum(str, Enum):  # noqa: UP042
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class POItemCreate(BaseModel):
    product_id: uuid.UUID
    ordered_quantity: Decimal = Field(..., gt=0, decimal_places=4, examples=[500.0000])
    unit_cost: Decimal = Field(..., gt=0, decimal_places=2, examples=[125.50])


class POItemUpdate(BaseModel):
    ordered_quantity: Decimal | None = Field(None, gt=0, decimal_places=4)
    unit_cost: Decimal | None = Field(None, gt=0, decimal_places=2)


class POItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    ordered_quantity: Decimal
    received_quantity: Decimal
    unit_cost: Decimal

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_cost(self) -> Decimal:
        return (self.ordered_quantity * self.unit_cost).quantize(Decimal("0.01"))


class POCreate(BaseModel):
    supplier_id: uuid.UUID
    po_number: str = Field(..., min_length=3, max_length=64, examples=["PO-2026-00891"])
    items: list[POItemCreate] = Field(..., min_length=1)
    currency: str = Field("USD", min_length=3, max_length=3)
    tax: Decimal = Field(Decimal("0.00"), ge=0, decimal_places=2)
    order_date: date | None = None
    expected_delivery_date: date | None = None
    notes: str | None = Field(None, max_length=4000)


class POUpdate(BaseModel):
    """Header fields editable while the PO is a DRAFT."""

    supplier_id: uuid.UUID | None = None
    currency: str | None = Field(None, min_length=3, max_length=3)
    tax: Decimal | None = Field(None, ge=0, decimal_places=2)
    order_date: date | None = None
    expected_delivery_date: date | None = None
    notes: str | None = Field(None, max_length=4000)


class PORead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    supplier_id: uuid.UUID
    po_number: str
    status: POStatusEnum
    currency: str
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    order_date: date
    expected_delivery_date: date | None = None
    notes: str | None = None
    created_by: uuid.UUID
    approved_by: uuid.UUID | None
    approved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    items: list[POItemRead] = []
