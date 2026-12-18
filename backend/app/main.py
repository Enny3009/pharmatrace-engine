import asyncio
import importlib

# app/main.py
import re
import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.context import client_ip_ctx, request_id_ctx, route_template_ctx, user_agent_ctx
from app.core.exceptions import register_exception_handlers
from app.core.idempotency import IdempotencyMiddleware
from app.core.logging import configure_logging
from app.core.metrics import HTTP_LATENCY, HTTP_REQUESTS, render_latest
from app.core.rate_limit import RateLimitMiddleware

configure_logging()
log = structlog.get_logger("http")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class CorrelationIdMiddleware:
    """
    Assigns every request an X-Request-ID (client-supplied if well-formed, else a UUID4),
    exposes it through ContextVars so audit rows, outbox events, log lines and error bodies
    all carry the same ID, echoes it on the response, and emits one structured access-log line
    plus Prometheus HTTP metrics (labelled by route template, not raw path).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        incoming = headers.get("x-request-id", "")
        req_id = incoming if _REQUEST_ID_RE.match(incoming) else str(uuid.uuid4())
        token = request_id_ctx.set(req_id)
        client = scope.get("client")
        ip_token = client_ip_ctx.set(client[0] if client else None)
        ua_token = user_agent_ctx.set((headers.get("user-agent") or "")[:255] or None)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=req_id)
        route_holder: dict[str, str] = {}
        route_token = route_template_ctx.set(route_holder)

        status_code = 500
        started = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = req_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - started
            template = route_holder.get("route", "unmatched")
            method = scope["method"]
            if template not in ("/metrics",):
                HTTP_REQUESTS.labels(method=method, route=template, status=str(status_code)).inc()
                HTTP_LATENCY.labels(method=method, route=template).observe(elapsed)
                log.info(
                    "http.request",
                    method=method,
                    path=scope["path"],
                    route=template,
                    status_code=status_code,
                    duration_ms=round(elapsed * 1000, 2),
                    client_ip=client[0] if client else None,
                )
            request_id_ctx.reset(token)
            client_ip_ctx.reset(ip_token)
            user_agent_ctx.reset(ua_token)
            route_template_ctx.reset(route_token)
            structlog.contextvars.clear_contextvars()


async def capture_route_template(request: Request) -> None:
    """App-wide dependency: records the matched route template for metrics/log labels."""
    holder = route_template_ctx.get()
    route = request.scope.get("route")
    if holder is not None and route is not None:
        template = getattr(route, "path_format", None) or route.path
        # Included routers report templates relative to their mount point; restore the API prefix.
        if request.url.path.startswith(settings.API_V1_STR) and not template.startswith(
            settings.API_V1_STR
        ):
            template = settings.API_V1_STR + template
        holder["route"] = template


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    log.info("app.startup", environment=settings.ENVIRONMENT)
    if settings.EXPOSE_DEBUG_TOKENS and settings.ENVIRONMENT != "development":
        raise RuntimeError("EXPOSE_DEBUG_TOKENS may only be enabled when ENVIRONMENT=development")
    # Load the background-task modules now (several seconds: Celery and its broker client), so the
    # first invitation, password reset or export doesn't make that person wait for it.
    for module in ("app.workers.notification_tasks", "app.workers.report_tasks"):
        try:
            await asyncio.to_thread(importlib.import_module, module)
        except Exception:  # noqa: BLE001 - the request path imports it again and reports properly
            log.warning("app.task_module_preload_failed", module=module)
    yield
    log.info("app.shutdown")


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description=(
        "Pharmaceutical inventory & regulatory ledger engine designed around "
        "21 CFR Part 11 / EU Annex 11 data-integrity controls"
    ),
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url=f"{settings.API_V1_STR}/docs",
    redoc_url=f"{settings.API_V1_STR}/redoc",
    lifespan=lifespan,
    dependencies=[Depends(capture_route_template)],
)

register_exception_handlers(app)

# Outermost-last-added: CORS -> CorrelationId/log/metrics -> RateLimit -> Idempotency -> routes.
app.add_middleware(IdempotencyMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID", "X-API-Key"],
    expose_headers=[
        "X-Request-ID",
        "Idempotent-Replayed",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
        "Retry-After",
    ],
)

app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/health", tags=["Health"], status_code=status.HTTP_200_OK)
async def health_check() -> dict[str, str]:
    return {"status": "HEALTHY", "service": settings.APP_NAME}


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Prometheus scrape endpoint (expose on the internal network only)."""
    body, content_type = render_latest()
    return Response(content=body, media_type=content_type)
