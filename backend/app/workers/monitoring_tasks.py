"""
Scheduled compliance & inventory monitoring (Celery Beat).

Each sweep does its work in the database and *emits domain events* (outbox) rather than sending
anything directly, so alerts flow through the same reliable relay -> notification pipeline as
user actions and appear in the audit/event history.
"""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import structlog
from sqlalchemy import Numeric, case, cast, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import database as db_module
from app.core.config import settings
from app.core.metrics import AUDIT_CHAIN_CHECKS
from app.core.state_machine import allowed_transitions
from app.models.approval import ApprovalRequest
from app.models.batch import Batch
from app.models.compliance import ComplianceIncident
from app.models.idempotency import IdempotencyKey
from app.models.inventory import Inventory, StockMovement
from app.models.organization import Organization
from app.models.platform import DailyComplianceMetric
from app.models.product import Product
from app.models.temperature import TemperatureDevice, TemperatureExcursion, TemperatureRecord
from app.models.transfer import InventoryAdjustment
from app.models.warehouse import StorageLocation
from app.services.audit_service import AuditService
from app.services.batch_service import BatchService
from app.services.excursion_service import ExcursionService, cold_chain_limits
from app.services.ledger_service import LedgerService
from app.services.rule_service import Effective, RuleService
from app.workers.celery_app import celery_app, run_with_dlq

log = structlog.get_logger("monitoring")


def _factory(session_factory=None):  # noqa: ANN001, ANN202
    return session_factory or db_module.worker_sessionmaker()


async def _rules_by_org(session: AsyncSession, rule_type: str) -> dict[uuid.UUID, Effective | None]:
    """Settings of one rule type for every active organization (None = switched off)."""
    return {
        org: await RuleService.effective(session, org, rule_type)
        for org in await _active_orgs(session)
    }


async def _active_orgs(session: AsyncSession) -> list[uuid.UUID]:
    return list(
        (
            await session.execute(select(Organization.id).where(Organization.status == "ACTIVE"))
        ).scalars()
    )


# ------------------------------------------------------------------ cold chain
async def check_temperature_excursions_async(session_factory=None) -> dict[str, int]:  # noqa: ANN001
    """Quarantines on duration even when the sensor went silent mid-excursion; flags offline devices."""
    now = datetime.now(UTC)
    quarantined = offline = 0
    async with _factory(session_factory)() as session:
        overdue = (
            (
                await session.execute(
                    select(TemperatureExcursion)
                    .where(
                        TemperatureExcursion.status.in_(("OPEN", "INVESTIGATING")),
                        TemperatureExcursion.ended_at.is_(None),
                        # Shortest allowed tolerance; each org's own limit is checked below.
                        TemperatureExcursion.started_at <= now - timedelta(minutes=1),
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        limits: dict[uuid.UUID, int] = {}
        for excursion in overdue:
            org = excursion.organization_id
            if org not in limits:
                limits[org] = (await cold_chain_limits(session, org))[1]
            duration = int((now - excursion.started_at).total_seconds())
            if duration < limits[org]:
                continue
            excursion.duration_seconds = duration
            location = (
                await session.execute(
                    select(StorageLocation).where(
                        StorageLocation.id == excursion.storage_location_id
                    )
                )
            ).scalar_one()
            batches = await ExcursionService.quarantine_location(
                session,
                excursion.organization_id,
                location,
                excursion,
                excursion.observed_temperature,
            )
            quarantined += len(batches)

        period = now.strftime("%Y%m%d%H")
        silent = (
            (
                await session.execute(
                    select(TemperatureDevice).where(
                        TemperatureDevice.status == "ACTIVE",
                        func.coalesce(
                            TemperatureDevice.last_seen_at, datetime(1970, 1, 1, tzinfo=UTC)
                        )
                        < now - timedelta(minutes=settings.DEVICE_OFFLINE_MINUTES),
                    )
                )
            )
            .scalars()
            .all()
        )
        for device in silent:
            await LedgerService.emit_event(
                session,
                organization_id=device.organization_id,
                event_type="temperature.device_offline",
                aggregate_type="TEMPERATURE_DEVICE",
                aggregate_id=device.id,
                payload={
                    "device_identifier": device.device_identifier,
                    "last_seen_at": device.last_seen_at,
                    "period": period,
                },
            )
            offline += 1
        await session.commit()
    return {"batches_quarantined": quarantined, "devices_offline": offline}


@celery_app.task(
    name="app.workers.monitoring_tasks.check_temperature_excursions", bind=True, max_retries=3
)
def check_temperature_excursions(self) -> dict[str, int]:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(check_temperature_excursions_async()))


# ------------------------------------------------------------------ expiry
async def sweep_expiring_batches_async(
    session_factory=None, today: date | None = None
) -> dict[str, int]:  # noqa: ANN001
    today = today or date.today()
    expired = warned = 0
    async with _factory(session_factory)() as session:
        to_expire = (
            (
                await session.execute(
                    select(Batch).where(
                        Batch.expiry_date <= today,
                        Batch.quality_status.notin_(("EXPIRED", "RECALLED", "REJECTED")),
                    )
                )
            )
            .scalars()
            .all()
        )
        for batch in to_expire:
            if "EXPIRED" in allowed_transitions("BATCH", batch.quality_status):
                await BatchService.block(
                    session,
                    batch.organization_id,
                    batch.id,
                    actor_id=None,
                    target="EXPIRED",
                    reason=f"Automatic expiry sweep: expiry date {batch.expiry_date.isoformat()} reached",
                )
                expired += 1

        stock = (
            select(Inventory.batch_id, func.sum(Inventory.quantity_on_hand).label("on_hand"))
            .group_by(Inventory.batch_id)
            .subquery()
        )
        # EXPIRY_WINDOW rule per organization; switched off -> no early warnings.
        expiry_rules = {
            org: rule
            for org, rule in (await _rules_by_org(session, "EXPIRY_WINDOW")).items()
            if rule is not None and rule.config.get("warning_days")
        }
        windows = {
            org: [int(d) for d in r.config["warning_days"]] for org, r in expiry_rules.items()
        }
        severities = {org: r.severity for org, r in expiry_rules.items() if r.severity}
        horizon = max((max(days) for days in windows.values()), default=0)
        upcoming = (
            await session.execute(
                select(Batch, Product.name, stock.c.on_hand)
                .join(Product, Product.id == Batch.product_id)
                .join(stock, stock.c.batch_id == Batch.id)
                .where(
                    Batch.expiry_date > today,
                    Batch.expiry_date <= today + timedelta(days=horizon),
                    Batch.quality_status.in_(("APPROVED", "PENDING", "QUARANTINED")),
                    stock.c.on_hand > 0,
                )
            )
        ).all()
        for batch, product_name, on_hand in upcoming:
            days = (batch.expiry_date - today).days
            tiers = [t for t in windows.get(batch.organization_id, []) if days <= t]
            if not tiers:
                continue
            tier = min(tiers)
            extra = {}
            if batch.organization_id in severities:
                extra["severity"] = severities[batch.organization_id]
            await LedgerService.emit_event(
                session,
                organization_id=batch.organization_id,
                event_type="batch.expiry_warning",
                aggregate_type="BATCH",
                aggregate_id=batch.id,
                payload={
                    "batch_number": batch.batch_number,
                    "lot_number": batch.lot_number,
                    "product_name": product_name,
                    "expiry_date": batch.expiry_date,
                    "days_to_expiry": days,
                    "tier": tier,
                    "quantity_on_hand": on_hand,
                    **extra,
                },
            )
            warned += 1
        await session.commit()
    return {"expired": expired, "warnings": warned}


@celery_app.task(
    name="app.workers.monitoring_tasks.sweep_expiring_batches", bind=True, max_retries=3
)
def sweep_expiring_batches(self) -> dict[str, int]:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(sweep_expiring_batches_async()))


# ------------------------------------------------------------------ low stock
async def check_low_stock_async(session_factory=None) -> int:  # noqa: ANN001
    today = date.today()
    sellable = (
        select(
            Inventory.product_id,
            func.coalesce(func.sum(Inventory.quantity_available), 0).label("available"),
        )
        .join(Batch, Batch.id == Inventory.batch_id)
        .where(
            Batch.quality_status == "APPROVED",
            Batch.release_status == "RELEASED",
            Batch.expiry_date > today,
        )
        .group_by(Inventory.product_id)
        .subquery()
    )
    async with _factory(session_factory)() as session:
        rows = (
            await session.execute(
                select(Product, func.coalesce(sellable.c.available, 0))
                .outerjoin(sellable, sellable.c.product_id == Product.id)
                .where(
                    Product.status == "ACTIVE",
                    func.coalesce(sellable.c.available, 0) <= Product.reorder_level,
                )
            )
        ).all()
        # LOW_STOCK rule per organization; switched off -> no low-stock alerts.
        rules = await _rules_by_org(session, "LOW_STOCK")
        rows = [r for r in rows if rules.get(r[0].organization_id) is not None]
        for product, available in rows:
            rule = rules[product.organization_id]
            await LedgerService.emit_event(
                session,
                organization_id=product.organization_id,
                event_type="inventory.low_stock",
                aggregate_type="PRODUCT",
                aggregate_id=product.id,
                payload={
                    "sku": product.sku,
                    "product_name": product.name,
                    "available": available,
                    "reorder_level": product.reorder_level,
                    "period": today.isoformat(),
                    **({"severity": rule.severity} if rule and rule.severity else {}),
                },
            )
        await session.commit()
    return len(rows)


@celery_app.task(name="app.workers.monitoring_tasks.check_low_stock", bind=True, max_retries=3)
def check_low_stock(self) -> int:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(check_low_stock_async()))


# ------------------------------------------------------------------ approvals
async def remind_pending_approvals_async(session_factory=None) -> int:  # noqa: ANN001
    cutoff = datetime.now(UTC) - timedelta(hours=settings.APPROVAL_REMINDER_HOURS)
    async with _factory(session_factory)() as session:
        stale = (
            (
                await session.execute(
                    select(ApprovalRequest).where(
                        ApprovalRequest.status == "PENDING", ApprovalRequest.requested_at <= cutoff
                    )
                )
            )
            .scalars()
            .all()
        )
        for req in stale:
            await LedgerService.emit_event(
                session,
                organization_id=req.organization_id,
                event_type="approval.reminder",
                aggregate_type="APPROVAL_REQUEST",
                aggregate_id=req.id,
                payload={
                    "request_type": req.request_type,
                    "requested_by": req.requested_by,
                    "period": date.today().isoformat(),
                },
            )
        await session.commit()
    return len(stale)


@celery_app.task(
    name="app.workers.monitoring_tasks.remind_pending_approvals", bind=True, max_retries=3
)
def remind_pending_approvals(self) -> int:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(remind_pending_approvals_async()))


# ------------------------------------------------------------------ audit integrity
async def verify_audit_hash_chains_async(session_factory=None) -> dict[str, bool]:  # noqa: ANN001
    results: dict[str, bool] = {}
    async with _factory(session_factory)() as session:
        for org_id in await _active_orgs(session):
            report = await AuditService.verify_chain_integrity(session, org_id)
            ok = bool(report.get("verified"))
            results[str(org_id)] = ok
            AUDIT_CHAIN_CHECKS.labels(result="verified" if ok else "tampered").inc()
            if ok:
                continue
            log.error("audit.chain_broken", organization_id=str(org_id), report=report)
            row = report.get("tampered_row_id")
            existing = (
                await session.execute(
                    select(ComplianceIncident.id).where(
                        ComplianceIncident.organization_id == org_id,
                        ComplianceIncident.incident_type == "DATA_INTEGRITY",
                        ComplianceIncident.status.in_(("OPEN", "ASSIGNED")),
                    )
                )
            ).first()
            if existing is None:
                incident = ComplianceIncident(
                    organization_id=org_id,
                    incident_type="DATA_INTEGRITY",
                    severity="CRITICAL",
                    reference_type="AUDIT_LEDGER",
                    reference_id=uuid.uuid5(uuid.NAMESPACE_OID, f"{org_id}:{row}"),
                    description=f"Audit hash chain verification failed at row {row}: {report.get('error')}",
                    status="OPEN",
                )
                session.add(incident)
                await session.flush()
            await LedgerService.emit_event(
                session,
                organization_id=org_id,
                event_type="compliance.audit_chain_broken",
                aggregate_type="AUDIT_LEDGER",
                aggregate_id=uuid.uuid5(uuid.NAMESPACE_OID, f"{org_id}:{row}"),
                payload={"tampered_row_id": row, "error": report.get("error")},
            )
        await session.commit()
    return results


@celery_app.task(
    name="app.workers.monitoring_tasks.verify_audit_hash_chains", bind=True, max_retries=2
)
def verify_audit_hash_chains(self) -> dict[str, bool]:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(verify_audit_hash_chains_async()))


# ------------------------------------------------------------------ nightly KPIs
async def aggregate_compliance_metrics_async(day: date | None = None, session_factory=None) -> int:  # noqa: ANN001
    day = day or date.today() - timedelta(days=1)
    written = 0
    async with _factory(session_factory)() as session:
        for org in await _active_orgs(session):
            on_day = lambda col: func.date(col) == day  # noqa: E731
            readings, in_range = (
                await session.execute(
                    select(
                        func.count(),
                        func.sum(case((TemperatureRecord.status != "EXCURSION", 1), else_=0)),
                    ).where(
                        TemperatureRecord.organization_id == org,
                        on_day(TemperatureRecord.recorded_at),
                    )
                )
            ).one()
            adherence = (
                round(Decimal(in_range or 0) * 100 / Decimal(readings), 2) if readings else None
            )
            values = {
                "temperature_readings": readings or 0,
                "temperature_adherence_pct": adherence,
                "excursions_opened": (
                    await session.execute(
                        select(func.count()).where(
                            TemperatureExcursion.organization_id == org,
                            on_day(TemperatureExcursion.started_at),
                        )
                    )
                ).scalar_one(),
                "write_off_units": (
                    await session.execute(
                        select(
                            func.coalesce(func.sum(cast(StockMovement.quantity, Numeric)), 0)
                        ).where(
                            StockMovement.organization_id == org,
                            StockMovement.reference_type == "WRITE_OFF",
                            on_day(StockMovement.created_at),
                        )
                    )
                ).scalar_one(),
                "adjustments": (
                    await session.execute(
                        select(func.count()).where(
                            InventoryAdjustment.organization_id == org,
                            InventoryAdjustment.status == "COMPLETED",
                            on_day(InventoryAdjustment.updated_at),
                        )
                    )
                ).scalar_one(),
                "stock_movements": (
                    await session.execute(
                        select(func.count()).where(
                            StockMovement.organization_id == org, on_day(StockMovement.created_at)
                        )
                    )
                ).scalar_one(),
                "open_incidents": (
                    await session.execute(
                        select(func.count()).where(
                            ComplianceIncident.organization_id == org,
                            ComplianceIncident.status.in_(("OPEN", "ASSIGNED")),
                        )
                    )
                ).scalar_one(),
                "open_critical_incidents": (
                    await session.execute(
                        select(func.count()).where(
                            ComplianceIncident.organization_id == org,
                            ComplianceIncident.status.in_(("OPEN", "ASSIGNED")),
                            ComplianceIncident.severity == "CRITICAL",
                        )
                    )
                ).scalar_one(),
                "expired_batches_with_stock": (
                    await session.execute(
                        select(func.count()).where(
                            Batch.organization_id == org,
                            Batch.expiry_date <= day,
                            Batch.quantity_available > 0,
                        )
                    )
                ).scalar_one(),
            }
            await session.execute(
                insert(DailyComplianceMetric)
                .values(
                    id=uuid.uuid4(),
                    organization_id=org,
                    metric_date=day,
                    scope="ORGANIZATION",
                    **values,
                )
                .on_conflict_do_update(constraint="uq_daily_metrics_org_date_scope", set_=values)
            )
            written += 1
        await session.commit()
    return written


@celery_app.task(
    name="app.workers.monitoring_tasks.aggregate_compliance_metrics", bind=True, max_retries=3
)
def aggregate_compliance_metrics(self) -> int:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(aggregate_compliance_metrics_async()))


async def weekly_compliance_summary_async(session_factory=None) -> int:  # noqa: ANN001
    since = date.today() - timedelta(days=7)
    async with _factory(session_factory)() as session:
        orgs = await _active_orgs(session)
        for org in orgs:
            row = (
                await session.execute(
                    select(
                        func.avg(DailyComplianceMetric.temperature_adherence_pct),
                        func.coalesce(func.sum(DailyComplianceMetric.excursions_opened), 0),
                        func.coalesce(func.sum(DailyComplianceMetric.write_off_units), 0),
                        func.coalesce(func.max(DailyComplianceMetric.open_incidents), 0),
                    ).where(
                        DailyComplianceMetric.organization_id == org,
                        DailyComplianceMetric.metric_date >= since,
                    )
                )
            ).one()
            await LedgerService.emit_event(
                session,
                organization_id=org,
                event_type="compliance.weekly_summary",
                aggregate_type="ORGANIZATION",
                aggregate_id=org,
                payload={
                    "week_starting": since,
                    "avg_temperature_adherence_pct": round(row[0], 2)
                    if row[0] is not None
                    else None,
                    "excursions": row[1],
                    "write_off_units": row[2],
                    "peak_open_incidents": row[3],
                    "period": since.isoformat(),
                },
            )
        await session.commit()
    return len(orgs)


@celery_app.task(
    name="app.workers.monitoring_tasks.weekly_compliance_summary", bind=True, max_retries=3
)
def weekly_compliance_summary(self) -> int:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(weekly_compliance_summary_async()))


# ------------------------------------------------------------------ housekeeping
async def cleanup_expired_idempotency_keys_async(session_factory=None) -> int:  # noqa: ANN001
    async with _factory(session_factory)() as session:
        result = await session.execute(
            delete(IdempotencyKey).where(IdempotencyKey.expires_at < datetime.now(UTC))
        )
        await session.commit()
        return result.rowcount or 0


@celery_app.task(
    name="app.workers.monitoring_tasks.cleanup_expired_idempotency_keys", bind=True, max_retries=3
)
def cleanup_expired_idempotency_keys(self) -> int:  # noqa: ANN001
    return run_with_dlq(self, lambda: asyncio.run(cleanup_expired_idempotency_keys_async()))
