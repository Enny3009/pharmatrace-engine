# app/schemas/approval.py
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ApprovalDecisionRequest(BaseModel):
    comments: str = Field(..., min_length=3, max_length=1000)


class ApprovalCommentCreate(BaseModel):
    body: str = Field(..., min_length=1, max_length=4000)


class ApprovalCommentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    approval_request_id: uuid.UUID
    user_id: uuid.UUID
    body: str
    created_at: datetime


class ApprovalRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    request_type: str
    reference_type: str
    reference_id: uuid.UUID
    reference_label: str | None = None
    status: str
    comments: str | None
    requested_by: uuid.UUID
    assigned_to: uuid.UUID | None
    requested_at: datetime
    approved_at: datetime | None
    rejected_at: datetime | None = None
