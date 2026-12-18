"""
Event-driven notifications.

Domain events (from the transactional outbox) are mapped by ``RULES`` to notifications:
who receives them (resolved by *permission*, so custom roles work automatically), severity,
text, channels and a dedupe key. ``fan_out`` creates one in-app ``Notification`` per recipient
plus ``NotificationDelivery`` rows for EMAIL / SMS, which a worker sends with retries.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.approval import ApprovalRequest
from app.models.notification import Notification, NotificationDelivery
from app.models.purchase_order import PurchaseOrder
from app.models.user import Permission, Role, RolePermission, User

DECIDE_PERMISSION = {
    "PURCHASE_ORDER": "purchase_order.approve",
    "INVENTORY_ADJUSTMENT": "inventory.adjust.approve",
    "STOCK_TRANSFER": "inventory.transfer.approve",
    "BATCH_RELEASE": "batch.release",
    "SUPPLIER_APPROVAL": "supplier.approve",
}


@dataclass
class NotificationSpec:
    type: str
    severity: str
    title: str
    message: str
    recipients: list[User]
    channels: set[str] = field(default_factory=lambda: {"IN_APP"})
    reference_type: str | None = None
    reference_id: uuid.UUID | None = None
    dedupe_key: str | None = None


async def users_with(db: AsyncSession, org_id: uuid.UUID, *permissions: str) -> list[User]:
    stmt = (
        select(User)
        .join(Role, Role.id == User.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            User.organization_id == org_id,
            User.is_active.is_(True),
            Permission.name.in_(permissions),
        )
        .distinct()
    )
    return list((await db.execute(stmt)).scalars())


async def _user(db: AsyncSession, user_id: object) -> list[User]:
    if not user_id:
        return []
    user = (
        await db.execute(select(User).where(User.id == uuid.UUID(str(user_id))))
    ).scalar_one_or_none()
    return [user] if user and user.is_active else []


def _id(payload: dict, key: str = "aggregate_id") -> uuid.UUID | None:
    value = payload.get(key)
    return uuid.UUID(str(value)) if value else None


Rule = Callable[[AsyncSession, uuid.UUID, dict], Awaitable[NotificationSpec | None]]


async def _excursion_quarantine(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    severity = p.get("severity", "HIGH")
    batches = ", ".join(p.get("quarantined_batches") or []) or "none (empty location)"
    return NotificationSpec(
        type="TEMPERATURE_EXCURSION",
        severity=severity,
        title=f"Cold-chain excursion at {p.get('location_code')}",
        message=(
            f"Temperature {p.get('temperature')} °C at {p.get('location_code')}. "
            f"Batches quarantined automatically: {batches}. A compliance incident has been opened."
        ),
        recipients=await users_with(db, org, "temperature.excursion.resolve", "compliance.manage"),
        channels={"IN_APP", "EMAIL", "SMS"} if severity == "CRITICAL" else {"IN_APP", "EMAIL"},
        reference_type="COMPLIANCE_INCIDENT",
        reference_id=_id(p),
    )


async def _excursion_detected(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="TEMPERATURE_EXCURSION",
        severity=p.get("severity", "HIGH"),
        title=f"Temperature out of range at {p.get('location_code')}",
        message=f"Reading {p.get('temperature')} °C (allowed {p.get('allowed')}). Check the storage unit now.",
        recipients=await users_with(db, org, "temperature.manage"),
        channels={"IN_APP", "EMAIL"},
        reference_type="TEMPERATURE_EXCURSION",
        reference_id=_id(p),
    )


async def _batch_quarantined(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="COMPLIANCE_ALERT",
        severity="HIGH",
        title="Batch placed on quarantine hold",
        message=f"Batch {p.get('aggregate_id')} was quarantined: {p.get('reason', 'see audit trail')}.",
        recipients=await users_with(db, org, "batch.release"),
        channels={"IN_APP", "EMAIL"},
        reference_type="BATCH",
        reference_id=_id(p),
    )


async def _batch_recalled(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="COMPLIANCE_ALERT",
        severity="CRITICAL",
        title="BATCH RECALL: stop all issuance immediately",
        message=f"Batch {p.get('aggregate_id')} has been recalled. Reason: {p.get('reason')}. Remaining stock is blocked.",
        recipients=await users_with(db, org, "inventory.issue", "compliance.manage"),
        channels={"IN_APP", "EMAIL", "SMS"},
        reference_type="BATCH",
        reference_id=_id(p),
    )


async def _batch_expired(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="EXPIRY_WARNING",
        severity="HIGH",
        title="Batch expired and blocked",
        message=f"Batch {p.get('batch_number', p.get('aggregate_id'))} reached its expiry date; {p.get('quantity_blocked')} units are blocked pending write-off.",
        recipients=await users_with(db, org, "inventory.write_off", "inventory.adjust.approve"),
        channels={"IN_APP", "EMAIL"},
        reference_type="BATCH",
        reference_id=_id(p),
    )


_SEVERITY_ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


async def _expiry_warning(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    days = int(p.get("days_to_expiry", 0))
    by_days = "HIGH" if days <= 7 else ("MEDIUM" if days <= 30 else "LOW")
    # The EXPIRY_WINDOW rule's severity sets the floor; a batch a week from expiry is at least HIGH.
    severity = max(by_days, p.get("severity") or by_days, key=_SEVERITY_ORDER.index)
    return NotificationSpec(
        type="EXPIRY_WARNING",
        severity=severity,
        title=f"Batch {p.get('batch_number')} expires in {days} day(s)",
        message=(
            f"{p.get('product_name')} batch {p.get('batch_number')} (lot {p.get('lot_number')}) expires on "
            f"{p.get('expiry_date')} with {p.get('quantity_on_hand')} units on hand. Prioritise it under FEFO."
        ),
        recipients=await users_with(db, org, "inventory.adjust.approve", "batch.quarantine"),
        channels={"IN_APP", "EMAIL"} if days <= 7 else {"IN_APP"},
        reference_type="BATCH",
        reference_id=_id(p),
        dedupe_key=f"expiry:{p.get('aggregate_id')}:{p.get('tier')}",
    )


async def _low_stock(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="INVENTORY_LOW",
        severity=p.get("severity") or "MEDIUM",
        title=f"Low stock: {p.get('sku')}",
        message=f"{p.get('product_name')} has {p.get('available')} units available (reorder level {p.get('reorder_level')}).",
        recipients=await users_with(db, org, "purchase_order.create", "inventory.adjust.approve"),
        channels={"IN_APP", "EMAIL"},
        reference_type="PRODUCT",
        reference_id=_id(p),
        dedupe_key=f"lowstock:{p.get('aggregate_id')}:{p.get('period')}",
    )


async def _approval_requested(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec | None:
    perm = DECIDE_PERMISSION.get(str(p.get("request_type")))
    if perm is None:
        return None
    requester = str(p.get("requested_by"))
    deciders = [u for u in await users_with(db, org, perm) if str(u.id) != requester]
    return NotificationSpec(
        type="APPROVAL_REQUIRED",
        severity="MEDIUM",
        title=f"Approval needed: {str(p.get('request_type')).replace('_', ' ').title()}",
        message="A request is waiting for your decision in the approvals queue.",
        recipients=deciders,
        channels={"IN_APP", "EMAIL"},
        reference_type="APPROVAL_REQUEST",
        reference_id=_id(p),
    )


async def _approval_reminder(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec | None:
    spec = await _approval_requested(db, org, p)
    if spec:
        spec.title = f"Reminder: {spec.title}"
        spec.message = (
            f"This request has been pending for over {settings.APPROVAL_REMINDER_HOURS} hours."
        )
        spec.dedupe_key = f"approval-reminder:{p.get('aggregate_id')}:{p.get('period')}"
    return spec


async def _approval_decided(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec | None:
    req = (
        await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == _id(p)))
    ).scalar_one_or_none()
    if req is None:
        return None
    return NotificationSpec(
        type="APPROVAL_DECIDED",
        severity="LOW",
        title=f"Your {req.request_type.replace('_', ' ').lower()} request was {req.status.lower()}",
        message=f"Comments: {req.comments or '-'}",
        recipients=await _user(db, req.requested_by),
        reference_type="APPROVAL_REQUEST",
        reference_id=req.id,
    )


async def _po_decided(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec | None:
    po = (
        await db.execute(select(PurchaseOrder).where(PurchaseOrder.id == _id(p)))
    ).scalar_one_or_none()
    if po is None:
        return None
    return NotificationSpec(
        type="PURCHASE_ORDER",
        severity="LOW",
        title=f"Purchase order {po.po_number} {po.status.lower()}",
        message=f"Status is now {po.status}.",
        recipients=await _user(db, po.created_by),
        channels={"IN_APP", "EMAIL"},
        reference_type="PURCHASE_ORDER",
        reference_id=po.id,
    )


async def _incident_created(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    severity = p.get("severity", "MEDIUM")
    return NotificationSpec(
        type="COMPLIANCE_ALERT",
        severity=severity,
        title=f"Compliance incident: {str(p.get('incident_type', '')).replace('_', ' ').title()}",
        message=str(p.get("description") or "A new compliance incident needs triage."),
        recipients=await users_with(db, org, "compliance.manage"),
        channels={"IN_APP", "EMAIL", "SMS"} if severity == "CRITICAL" else {"IN_APP", "EMAIL"},
        reference_type="COMPLIANCE_INCIDENT",
        reference_id=_id(p),
    )


async def _incident_assigned(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="COMPLIANCE_ALERT",
        severity="MEDIUM",
        title="A compliance incident was assigned to you",
        message=str(p.get("comments") or "Please investigate and document the resolution."),
        recipients=await _user(db, p.get("assigned_to")),
        channels={"IN_APP", "EMAIL"},
        reference_type="COMPLIANCE_INCIDENT",
        reference_id=_id(p),
    )


async def _account_locked(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    owner = await _user(db, p.get("aggregate_id"))
    admins = await users_with(db, org, "user.manage")
    return NotificationSpec(
        type="SECURITY",
        severity="HIGH",
        title="Account locked after repeated failed sign-ins",
        message=f"The account {p.get('email')} was locked until {p.get('locked_until')}.",
        recipients=owner + [a for a in admins if a not in owner],
        channels={"IN_APP", "EMAIL"},
        reference_type="USER",
        reference_id=_id(p),
    )


async def _token_reuse(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="SECURITY",
        severity="CRITICAL",
        title="Suspicious sign-in activity: sessions revoked",
        message="A previously used refresh token was presented again. All sessions in that family were revoked; change your password if this was not you.",
        recipients=await _user(db, p.get("aggregate_id")),
        channels={"IN_APP", "EMAIL"},
        reference_type="USER",
        reference_id=_id(p),
    )


async def _chain_broken(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="DATA_INTEGRITY",
        severity="CRITICAL",
        title="AUDIT TRAIL INTEGRITY FAILURE",
        message=f"Hash-chain verification failed at ledger row {p.get('tampered_row_id')}: {p.get('error')}",
        recipients=await users_with(db, org, "audit.verify", "user.manage"),
        channels={"IN_APP", "EMAIL", "SMS"},
        reference_type="AUDIT_LEDGER",
        reference_id=None,
        dedupe_key=f"chain:{p.get('tampered_row_id')}",
    )


async def _write_off(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="COMPLIANCE_ALERT",
        severity="LOW",
        title="Stock written off",
        message=f"{p.get('written_off')} units written off ({p.get('category')}): {p.get('reason')}",
        recipients=await users_with(db, org, "compliance.manage"),
        reference_type="INVENTORY",
        reference_id=_id(p),
    )


async def _device_offline(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    return NotificationSpec(
        type="DEVICE_OFFLINE",
        severity="HIGH",
        title=f"Temperature sensor offline: {p.get('device_identifier')}",
        message=f"No reading since {p.get('last_seen_at') or 'registration'}. The location is unmonitored.",
        recipients=await users_with(db, org, "temperature.manage"),
        channels={"IN_APP", "EMAIL"},
        reference_type="TEMPERATURE_DEVICE",
        reference_id=_id(p),
        dedupe_key=f"offline:{p.get('aggregate_id')}:{p.get('period')}",
    )


async def _weekly_summary(db: AsyncSession, org: uuid.UUID, p: dict) -> NotificationSpec:
    adherence = p.get("avg_temperature_adherence_pct")
    return NotificationSpec(
        type="COMPLIANCE_SUMMARY",
        severity="LOW",
        title=f"Weekly compliance summary (week of {p.get('week_starting')})",
        message=(
            f"Temperature adherence: {adherence if adherence is not None else 'n/a'}%. "
            f"Excursions: {p.get('excursions')}. Units written off: {p.get('write_off_units')}. "
            f"Peak open incidents: {p.get('peak_open_incidents')}."
        ),
        recipients=await users_with(db, org, "compliance.manage"),
        channels={"IN_APP", "EMAIL"},
        reference_type="ORGANIZATION",
        reference_id=org,
        dedupe_key=f"weekly:{p.get('period')}",
    )


RULES: dict[str, Rule] = {
    "compliance.weekly_summary": _weekly_summary,
    "temperature.excursion": _excursion_quarantine,
    "temperature.excursion_detected": _excursion_detected,
    "temperature.device_offline": _device_offline,
    "batch.quarantined": _batch_quarantined,
    "batch.recalled": _batch_recalled,
    "batch.expired": _batch_expired,
    "batch.expiry_warning": _expiry_warning,
    "inventory.low_stock": _low_stock,
    "inventory.written_off": _write_off,
    "approval.requested": _approval_requested,
    "approval.reminder": _approval_reminder,
    "approval.approved": _approval_decided,
    "approval.rejected": _approval_decided,
    "purchase_order.approved": _po_decided,
    "purchase_order.rejected": _po_decided,
    "compliance.incident_created": _incident_created,
    "compliance.incident_assigned": _incident_assigned,
    "compliance.audit_chain_broken": _chain_broken,
    "security.account_locked": _account_locked,
    "security.refresh_token_reuse": _token_reuse,
}


def _email_body(spec: NotificationSpec, user: User) -> dict[str, str]:
    link = f"{settings.FRONTEND_URL}/notifications"
    text = f"Hello {user.first_name},\n\n{spec.message}\n\nSeverity: {spec.severity}\nOpen PharmaTrace: {link}\n"
    html = (
        f"<p>Hello {user.first_name},</p><p>{spec.message}</p>"
        f"<p><strong>Severity:</strong> {spec.severity}</p><p><a href='{link}'>Open PharmaTrace</a></p>"
    )
    return {"text": text, "html": html}


async def fan_out(
    db: AsyncSession, organization_id: uuid.UUID, event_type: str, payload: dict
) -> list[uuid.UUID]:
    """Creates notifications + pending deliveries for one event. Returns delivery ids to send."""
    rule = RULES.get(event_type)
    if rule is None:
        return []
    spec = await rule(db, organization_id, payload)
    if spec is None or not spec.recipients:
        return []

    dedupe = (
        spec.dedupe_key or f"{event_type}:{payload.get('event_id') or payload.get('aggregate_id')}"
    )
    deliveries: list[uuid.UUID] = []
    now = datetime.now(UTC)
    for user in {u.id: u for u in spec.recipients}.values():
        notification_id = uuid.uuid4()
        inserted = (
            await db.execute(
                insert(Notification)
                .values(
                    id=notification_id,
                    organization_id=organization_id,
                    user_id=user.id,
                    type=spec.type,
                    title=spec.title[:255],
                    message=spec.message,
                    severity=spec.severity,
                    reference_type=spec.reference_type,
                    reference_id=spec.reference_id,
                    dedupe_key=dedupe[:255],
                    created_at=now,
                )
                .on_conflict_do_nothing(constraint="uq_notifications_user_dedupe")
                .returning(Notification.id)
            )
        ).scalar_one_or_none()
        if inserted is None:
            continue  # already notified for this exact alert
        if "EMAIL" in spec.channels and user.email:
            d = NotificationDelivery(
                notification_id=inserted,
                channel="EMAIL",
                recipient=user.email,
                subject=f"[PharmaTrace][{spec.severity}] {spec.title}"[:255],
                body=_email_body(spec, user),
                next_attempt_at=now,
            )
            db.add(d)
            await db.flush()
            deliveries.append(d.id)
        if "SMS" in spec.channels and user.phone:
            d = NotificationDelivery(
                notification_id=inserted,
                channel="SMS",
                recipient=user.phone,
                body={"text": f"PharmaTrace {spec.severity}: {spec.title}. {spec.message}"[:600]},
                next_attempt_at=now,
            )
            db.add(d)
            await db.flush()
            deliveries.append(d.id)
    return deliveries
