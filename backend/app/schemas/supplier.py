import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class SupplierComplianceStatus(str, Enum):  # noqa: UP042
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    UNDER_REVIEW = "UNDER_REVIEW"
    REJECTED = "REJECTED"


class SupplierStatus(str, Enum):  # noqa: UP042
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    SUSPENDED = "SUSPENDED"


class _SupplierContact(BaseModel):
    registration_number: str | None = Field(None, max_length=128)
    contact_name: str | None = Field(None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=32)
    address: str | None = Field(None, max_length=2000)
    country: str | None = Field(None, min_length=2, max_length=2, description="ISO 3166-1 alpha-2")


class SupplierCreate(_SupplierContact):
    supplier_code: str = Field(..., min_length=2, max_length=64, examples=["SUP-LONZA-01"])
    name: str = Field(..., min_length=2, max_length=255, examples=["Lonza Biologics AG"])


class SupplierUpdate(_SupplierContact):
    name: str | None = Field(None, min_length=2, max_length=255)


class SupplierStatusChange(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class SupplierRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    supplier_code: str
    name: str
    status: str
    compliance_status: SupplierComplianceStatus
    registration_number: str | None = None
    contact_name: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    country: str | None = None
    created_at: datetime
    updated_at: datetime
