import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.auth import RoleRead


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=12, max_length=128)
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    phone: str | None = Field(None, max_length=32)
    role_name: str = Field(
        ..., description="Name of an existing role in your organization", examples=["QA_OFFICER"]
    )


class UserUpdate(BaseModel):
    first_name: str | None = Field(None, min_length=1, max_length=100)
    last_name: str | None = Field(None, min_length=1, max_length=100)
    phone: str | None = Field(None, max_length=32)


class UserRoleChange(BaseModel):
    role_name: str = Field(..., examples=["INVENTORY_MANAGER"])


class UserStatusChange(BaseModel):
    is_active: bool
    reason: str = Field(..., min_length=3, max_length=500)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    phone: str | None = None
    is_active: bool
    last_login_at: datetime | None = None
    locked_until: datetime | None = None
    role: RoleRead
    created_at: datetime
