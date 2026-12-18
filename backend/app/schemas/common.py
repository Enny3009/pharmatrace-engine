# app/schemas/common.py
import re
import uuid
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, Field

_E164 = re.compile(r"^\+[1-9]\d{6,14}$")


def _mobile(value: str | None) -> str | None:
    """International (E.164) mobile number, needed to deliver SMS alerts. Spaces are ignored."""
    if value is None:
        return None
    compact = re.sub(r"[\s\-()]", "", value)
    if not compact:
        return None
    if not _E164.match(compact):
        raise ValueError(
            "Use international format: a + and the country code, then the number, "
            "for example +14155550100."
        )
    return compact


MobileNumber = Annotated[str | None, AfterValidator(_mobile)]

T = TypeVar("T")


class PaginationParams(BaseModel):
    page: int = Field(1, ge=1, description="Page number")
    limit: int = Field(50, ge=1, le=100, description="Items per page")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    limit: int
    total_pages: int

    @classmethod
    def build(cls, items: list[T], total: int, page: int, limit: int) -> "PaginatedResponse[T]":
        return cls(
            items=items,
            total=total,
            page=page,
            limit=limit,
            total_pages=(total + limit - 1) // limit if total else 0,
        )


class DecisionRequest(BaseModel):
    """Body for approve/reject style decisions."""

    comments: str = Field(..., min_length=3, max_length=1000)


class OptionalCommentRequest(BaseModel):
    comments: str | None = Field(None, max_length=1000)


class ReasonRequest(BaseModel):
    """Body for cancel / withdraw style actions."""

    reason: str = Field(..., min_length=3, max_length=1000)


class BulkDeleteRequest(BaseModel):
    """Records to delete permanently. Only records nothing refers to yet are deleted."""

    ids: list[uuid.UUID] = Field(..., min_length=1, max_length=100)


class DeletedItem(BaseModel):
    id: uuid.UUID
    label: str


class SkippedItem(BaseModel):
    id: uuid.UUID
    label: str | None
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: list[DeletedItem]
    skipped: list[SkippedItem]
