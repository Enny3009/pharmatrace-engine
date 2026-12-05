# app/schemas/common.py
import uuid
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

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
