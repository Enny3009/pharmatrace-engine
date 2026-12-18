import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class SignatureMeaningEnum(str, Enum):  # noqa: UP042
    AUTHORED = "AUTHORED"
    COMPOUNDED = "COMPOUNDED"
    VERIFIED = "VERIFIED"
    QC_APPROVED = "QC_APPROVED"
    FINAL_RELEASE = "FINAL_RELEASE"
    QUARANTINE_HOLD = "QUARANTINE_HOLD"
    QUARANTINE_RELEASE = "QUARANTINE_RELEASE"
    RECALL = "RECALL"
    REJECTION = "REJECTION"
    WRITE_OFF = "WRITE_OFF"


class SignedActionRequest(BaseModel):
    """Body for any action requiring a 21 CFR Part 11 electronic signature."""

    reauth_password: str = Field(
        ..., min_length=1, description="Signer re-enters their password (§11.200)"
    )
    signature_meaning: SignatureMeaningEnum
    reason: str = Field(..., min_length=5, max_length=2000)


class ElectronicSignatureRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    user_id: uuid.UUID
    signature_meaning: SignatureMeaningEnum
    snapshot_payload_hash: str
    signature_timestamp: datetime
    ip_address: str
    signer_name: str | None = None
    reason: str | None = None
