"""
Asynchronous report exports.

The API records a PENDING ``report_exports`` row and enqueues ``generate_report_export``. The task
renders CSV or XLSX from the same report functions the JSON endpoints use, stores the file in the
reports bucket and marks the job COMPLETED (or FAILED with the error). A periodic sweep re-queues
jobs that were never picked up (e.g. broker briefly unavailable at request time).
"""

import asyncio
import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core import database as db_module
from app.core.config import settings
from app.core.storage import put_object
from app.models.platform import ReportExport
from app.services.report_service import REPORTS, ReportFilters
from app.workers.celery_app import celery_app

CONTENT_TYPES = {
    "CSV": "text/csv",
    "XLSX": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def render(rows: list[dict], file_format: str, title: str) -> bytes:
    columns = list(rows[0].keys()) if rows else ["no_data"]
    if file_format == "CSV":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue().encode("utf-8")

    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([row.get(c) for c in columns])
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def _generate(export_id: uuid.UUID, session_factory=None) -> str:  # noqa: ANN001
    factory = session_factory or db_module.worker_sessionmaker()
    async with factory() as session:
        job = (
            await session.execute(
                select(ReportExport)
                .where(ReportExport.id == export_id)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if job is None or job.status not in ("PENDING", "FAILED"):
            return "skipped"
        job.status = "PROCESSING"
        await session.commit()

        try:
            rows = await REPORTS[job.report_type](
                session, job.organization_id, ReportFilters.from_dict(job.filters)
            )
            payload = render(rows, job.file_format, job.report_type.title())
            key = (
                f"{job.organization_id}/{job.report_type.lower()}/"
                f"{datetime.now(UTC):%Y%m%dT%H%M%S}_{job.id}.{job.file_format.lower()}"
            )
            put_object(settings.MINIO_BUCKET_REPORTS, key, payload, CONTENT_TYPES[job.file_format])
            job.status = "COMPLETED"
            job.row_count = len(rows)
            job.object_key = key
            job.error_message = None
        except Exception as exc:  # noqa: BLE001 - surface any failure on the job record
            job.status = "FAILED"
            job.error_message = f"{type(exc).__name__}: {exc}"[:2000]
        job.completed_at = datetime.now(UTC)
        await session.commit()
        return job.status


@celery_app.task(
    name="app.workers.report_tasks.generate_report_export",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    max_retries=5,
)
def generate_report_export(export_id: str) -> str:
    return asyncio.run(_generate(uuid.UUID(export_id)))


async def _requeue_stale() -> int:
    cutoff = datetime.now(UTC) - timedelta(minutes=5)
    async with db_module.worker_sessionmaker()() as session:
        ids = (
            (
                await session.execute(
                    select(ReportExport.id).where(
                        ReportExport.status == "PENDING", ReportExport.created_at < cutoff
                    )
                )
            )
            .scalars()
            .all()
        )
    for export_id in ids:
        generate_report_export.apply_async(args=[str(export_id)], queue="q.pharma.reports")
    return len(ids)


@celery_app.task(name="app.workers.report_tasks.requeue_stale_exports")
def requeue_stale_exports() -> int:
    return asyncio.run(_requeue_stale())
