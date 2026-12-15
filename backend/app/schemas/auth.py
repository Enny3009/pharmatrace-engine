import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.common import MobileNumber


class TenantRegisterRequest(BaseModel):
    # Organization Details
    organization_name: str = Field(..., min_length=2, max_length=255)
    legal_name: str = Field(..., min_length=2, max_length=255)
    license_number: str = Field(
        ...,
        min_length=3,
        max_length=128,
        description="FDA/DEA establishment identifier or state license",
    )

    # Initial Admin User Details
    admin_email: EmailStr
    admin_password: str = Field(..., min_length=12, max_length=128)
    admin_first_name: str = Field(..., min_length=1, max_length=100)
    admin_last_name: str = Field(..., min_length=1, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)
    organization_id: uuid.UUID | None = Field(
        None, description="Optional: restricts sign-in to this organization."
    )


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=12, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    organization_id: uuid.UUID | None = None


class ForgotPasswordResponse(BaseModel):
    message: str
    debug_reset_token: str | None = Field(
        None, description="Only populated in development with EXPOSE_DEBUG_TOKENS=true."
    )


class PasswordTokenCheck(BaseModel):
    token: str = Field(..., min_length=20, max_length=256)


class PasswordTokenStatus(BaseModel):
    usable: bool


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=20)
    new_password: str = Field(..., min_length=12, max_length=128)


class ProfileUpdate(BaseModel):
    first_name: str | None = Field(None, min_length=1, max_length=100)
    last_name: str | None = Field(None, min_length=1, max_length=100)
    phone: MobileNumber = Field(None, max_length=32)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    legal_name: str
    license_number: str
    genesis_hash: str
    status: str
    created_at: datetime


class UserProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    is_active: bool
    organization_id: uuid.UUID
    phone: str | None = None
    last_login_at: datetime | None = None
    role: RoleRead
    organization: OrganizationRead
    permissions: list[str] = Field(
        default_factory=list, description="Effective permissions granted by the user's role."
    )

    @classmethod
    def from_user(cls, user: object) -> "UserProfileRead":
        data = cls.model_validate(user)
        data.permissions = sorted(getattr(user, "permissions", frozenset()))
        return data
