import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DosageFormEnum(str, Enum):  # noqa: UP042
    VIAL = "VIAL"
    TABLET = "TABLET"
    CAPSULE = "CAPSULE"
    AMPOULE = "AMPOULE"
    SUSPENSION = "SUSPENSION"
    SOLUTION = "SOLUTION"
    POWDER = "POWDER"
    PREFILLED_SYRINGE = "PREFILLED_SYRINGE"


class _TemperatureBounds(BaseModel):
    @model_validator(mode="after")
    def validate_temperature_bounds(self):  # noqa: ANN201
        lo = getattr(self, "min_temperature", None)
        hi = getattr(self, "max_temperature", None)
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(
                "The minimum temperature cannot be higher than the maximum temperature."
            )
        mx = getattr(self, "maximum_stock_level", None)
        ro = getattr(self, "reorder_level", None)
        if mx is not None and ro is not None and mx < ro:
            raise ValueError("The maximum stock level cannot be below the reorder level.")
        return self


class ProductCreate(_TemperatureBounds):
    sku: str = Field(..., min_length=3, max_length=100, examples=["SKU-VAX-001"])
    name: str = Field(..., min_length=2, max_length=255, examples=["Novis-mRNA Spike Antigen"])
    generic_name: str | None = Field(None, max_length=255)
    brand_name: str | None = Field(None, max_length=255)
    description: str | None = Field(None, max_length=4000)
    manufacturer: str | None = Field(None, max_length=255)
    strength: str | None = Field(None, max_length=64, examples=["40 mg/mL"])
    unit_of_measure: str = Field("UNIT", max_length=32, examples=["VIAL", "BOX", "mL"])
    dosage_form: DosageFormEnum
    storage_type: str = Field(..., min_length=2, max_length=32, examples=["REFRIGERATED_2_8C"])
    min_temperature: Decimal = Field(..., decimal_places=2, examples=[2.00])
    max_temperature: Decimal = Field(..., decimal_places=2, examples=[8.00])
    requires_temperature_monitoring: bool = True
    requires_batch_tracking: bool = True
    requires_expiry_tracking: bool = True
    reorder_level: Decimal = Field(..., ge=0, decimal_places=4, examples=[500.0000])
    maximum_stock_level: Decimal | None = Field(None, ge=0, decimal_places=4)
    category_id: uuid.UUID | None = None


class ProductUpdate(_TemperatureBounds):
    name: str | None = Field(None, min_length=2, max_length=255)
    generic_name: str | None = None
    brand_name: str | None = None
    description: str | None = None
    manufacturer: str | None = None
    strength: str | None = None
    unit_of_measure: str | None = Field(None, max_length=32)
    storage_type: str | None = None
    min_temperature: Decimal | None = None
    max_temperature: Decimal | None = None
    requires_temperature_monitoring: bool | None = None
    requires_batch_tracking: bool | None = None
    requires_expiry_tracking: bool | None = None
    reorder_level: Decimal | None = Field(None, ge=0)
    maximum_stock_level: Decimal | None = Field(None, ge=0)
    category_id: uuid.UUID | None = None


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    sku: str
    name: str
    generic_name: str | None
    brand_name: str | None = None
    description: str | None = None
    manufacturer: str | None = None
    strength: str | None = None
    unit_of_measure: str
    dosage_form: DosageFormEnum
    storage_type: str
    min_temperature: Decimal
    max_temperature: Decimal
    requires_temperature_monitoring: bool
    requires_batch_tracking: bool
    requires_expiry_tracking: bool
    reorder_level: Decimal
    maximum_stock_level: Decimal | None = None
    category_id: uuid.UUID | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class ProductCategoryCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=128, examples=["Vaccines"])
    description: str | None = Field(None, max_length=2000)


class ProductCategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=128)
    description: str | None = Field(None, max_length=2000)


class ProductCategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
