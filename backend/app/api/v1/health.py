import asyncio
from typing import Any

from fastapi import APIRouter, Response, status
from kombu import Connection
from sqlalchemy import text

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis import get_redis_client

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live", summary="Liveness probe (process is up)")
async def live() -> dict[str, str]:
    return {"status": "alive"}


async def _check_postgres() -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(text("SELECT 1"))


async def _check_redis() -> None:
    client = get_redis_client()
    try:
        await client.ping()
    finally:
        await client.aclose()


def _check_broker_sync() -> None:
    with Connection(settings.CELERY_BROKER_URL, connect_timeout=2) as conn:
        conn.ensure_connection(max_retries=1)


async def _check_broker() -> None:
    await asyncio.to_thread(_check_broker_sync)


@router.get("/ready", summary="Readiness probe (PostgreSQL, Redis, message broker)")
async def ready(response: Response) -> dict[str, Any]:
    checks = {
        "postgres": _check_postgres,
        "redis": _check_redis,
        "broker": _check_broker,
    }
    results: dict[str, str] = {}
    for name, check in checks.items():
        try:
            await asyncio.wait_for(check(), timeout=3)
            results[name] = "ok"
        except Exception as exc:  # noqa: BLE001 - report any dependency failure
            results[name] = f"error: {type(exc).__name__}"

    healthy = all(v == "ok" for v in results.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if healthy else "degraded", "checks": results}
