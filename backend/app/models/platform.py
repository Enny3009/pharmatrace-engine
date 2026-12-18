"""Platform-level entities: approval discussion threads, integration API keys, export jobs."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TenantMixin, UUIDPrimaryKeyMixin, utc_now


class ApprovalComment(Base, UUIDPrimaryKeyMixin, TenantMixin):
    __tablename__ = "approval_comments"

    approval_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("approval_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )


class ApiKey(Base, UUIDPrimaryKeyMixin, TenantMixin):
    """
    Machine credentials for integrations (ERP, WMS, sensor gateways).

    Only the SHA-256 of the secret is stored; the plaintext is shown exactly once at creation.
    ``prefix`` (first 8 chars) lets operators identify a key in logs without exposing it.
    """

    __tablename__ = "api_keys"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    permissions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    created_by: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )


class ReportExport(Base, UUIDPrimaryKeyMixin, TenantMixin):
    """Asynchronous report export job (CSV / XLSX rendered by a Celery worker into object storage)."""

    __tablename__ = "report_exports"

    report_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # INVENTORY, COMPLIANCE, AUDIT, ...
    file_format: Mapped[str] = mapped_column(String(8), nullable=False)  # CSV, XLSX
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False, index=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )


class BatchCertificate(Base, UUIDPrimaryKeyMixin, TenantMixin):
    """
    Immutable record of a generated Certificate of Analysis.

    The PDF lives in a MinIO/S3 bucket with Object Lock (WORM, COMPLIANCE mode) until
    ``retain_until``; ``sha256`` lets anyone verify a downloaded copy was not altered.
    """

    __tablename__ = "batch_certificates"

    batch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("batches.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    signature_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("electronic_signatures.id", ondelete="RESTRICT"), nullable=True
    )
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    worm_protected: Mapped[bool] = mapped_column(default=False, nullable=False)
    retain_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )


class DailyComplianceMetric(Base, UUIDPrimaryKeyMixin, TenantMixin):
    """Nightly pre-aggregated KPIs per organization (and per warehouse) for dashboards and trends."""

    __tablename__ = "daily_compliance_metrics"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "metric_date", "scope", name="uq_daily_metrics_org_date_scope"
        ),
    )

    metric_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    scope: Mapped[str] = mapped_column(
        String(64), nullable=False, default="ORGANIZATION"
    )  # ORGANIZATION or warehouse code
    temperature_readings: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    temperature_adherence_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    excursions_opened: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    write_off_units: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal("0"), nullable=False
    )
    adjustments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stock_movements: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    open_incidents: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    open_critical_incidents: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expired_batches_with_stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
