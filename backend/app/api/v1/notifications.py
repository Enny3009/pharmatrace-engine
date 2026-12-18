# app/api/v1/notifications.py
"""The signed-in user's own in-app notifications."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, page_params, paginate
from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import ResourceNotFound
from app.models.notification import Notification
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.notification import NotificationRead

router = APIRouter(prefix="/notifications", tags=["Regulatory Alerts & Notifications"])


class UnreadCount(BaseModel):
    unread: int


def _mine(user: User):  # noqa: ANN202
    return select(Notification).where(
        Notification.organization_id == user.organization_id, Notification.user_id == user.id
    )


@router.get("", response_model=PaginatedResponse[NotificationRead], summary="List my notifications")
async def list_notifications(
    unread_only: bool = Query(False),
    type_filter: str | None = Query(None, alias="type"),
    severity: str | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[NotificationRead]:
    stmt = _mine(current_user)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    if type_filter:
        stmt = stmt.where(Notification.type == type_filter.upper())
    if severity:
        stmt = stmt.where(Notification.severity == severity.upper())
    return await paginate(
        db,
        stmt,
        params,
        NotificationRead,
        sortable={"created_at": Notification.created_at},
        default_sort=Notification.created_at,
    )


@router.get(
    "/unread", response_model=PaginatedResponse[NotificationRead], summary="My unread notifications"
)
async def unread_notifications(
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[NotificationRead]:
    stmt = _mine(current_user).where(Notification.read_at.is_(None))
    return await paginate(
        db,
        stmt,
        params,
        NotificationRead,
        sortable={"created_at": Notification.created_at},
        default_sort=Notification.created_at,
    )


@router.get("/unread/count", response_model=UnreadCount, summary="Unread badge count")
async def unread_count(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)
) -> UnreadCount:
    count = (
        await db.execute(
            select(func.count()).select_from(
                _mine(current_user).where(Notification.read_at.is_(None)).subquery()
            )
        )
    ).scalar_one()
    return UnreadCount(unread=count)


@router.post("/{notification_id}/read", response_model=NotificationRead, summary="Mark as read")
async def mark_read(
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Notification:
    notif = (
        await db.execute(_mine(current_user).where(Notification.id == notification_id))
    ).scalar_one_or_none()
    if notif is None:
        raise ResourceNotFound("Notification not found.")
    if notif.read_at is None:
        notif.read_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(notif)
    return notif


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT, summary="Mark all as read")
async def mark_all_read(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)
) -> Response:
    await db.execute(
        update(Notification)
        .where(
            Notification.organization_id == current_user.organization_id,
            Notification.user_id == current_user.id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
