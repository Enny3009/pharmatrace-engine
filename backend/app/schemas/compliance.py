# app/schemas/compliance.py
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
RuleType = Literal[
    "TEMPERATURE_THRESHOLD",
    "EXPIRY_WINDOW",
    "ADJUSTMENT_LIMIT",
    "SUPPLIER_VERIFICATION",
    "LOW_STOCK",
    "QUARANTINE_TRANSFER_BLOCK",
]
IncidentType = Literal[
    "TEMPERATURE_EXCURSION",
    "EXPIRED_PRODUCT",
    "UNAUTHORIZED_ADJUSTMENT",
    "INVENTORY_MISMATCH",
    "MISSING_DOCUMENTATION",
    "UNAPPROVED_SUPPLIER",
    "BATCH_ISSUE",
    "DATA_INTEGRITY",
]


class ComplianceRuleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    description: str | None = Field(None, max_length=2000)
    rule_type: RuleType
    configuration: dict[str, Any] = Field(..., examples=[{"days_before_expiry": 30}])
    severity: Severity = "MEDIUM"
    enabled: bool = True


class ComplianceRuleUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=128)
    description: str | None = Field(None, max_length=2000)
    configuration: dict[str, Any] | None = None
    severity: Severity | None = None


class ComplianceRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    description: str | None = None
    rule_type: str
    configuration: dict[str, Any]
    severity: str
    enabled: bool
    created_at: datetime
    updated_at: datetime


class ComplianceIncidentCreate(BaseModel):
    incident_type: IncidentType
    severity: Severity
    reference_type: str = Field(..., max_length=64, examples=["BATCH", "INVENTORY", "SUPPLIER"])
    reference_id: uuid.UUID
    description: str = Field(..., min_length=10, max_length=8000)
    assigned_to: uuid.UUID | None = None


class ComplianceIncidentUpdate(BaseModel):
    severity: Severity | None = None
    description: str | None = Field(None, min_length=10, max_length=8000)


class IncidentAssign(BaseModel):
    assigned_to: uuid.UUID
    comments: str | None = Field(None, max_length=2000)


class IncidentResolutionRequest(BaseModel):
    resolution_notes: str = Field(..., min_length=5, max_length=8000)


class ComplianceIncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    incident_type: str
    severity: str
    reference_type: str
    reference_id: uuid.UUID
    description: str
    status: str
    reported_by: uuid.UUID | None = None
    assigned_to: uuid.UUID | None
    resolved_by: uuid.UUID | None
    resolution: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
