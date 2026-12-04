"""
Redis rate limiting (ASGI middleware).

Policies (``limit/window_seconds`` from settings):

* AUTH    - login / register / refresh / password reset, keyed by client IP (credential stuffing)
* INGEST  - sensor ingestion, keyed by device API key (runaway gateways)
* DEFAULT - every other API call, keyed by user (JWT subject) or API key, else IP

Algorithm: sliding-window counter (current fixed window + weighted previous window), executed
atomically in a Lua script, so bursts at window boundaries cannot double the allowance.
Responses carry ``X-RateLimit-*`` headers; rejections are 429 with ``Retry-After``.
The limiter fails open: if Redis is unreachable requests are served and a warning is logged.
"""

import hashlib
import json
import time

import jwt
import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import redis as redis_module
from app.core.config import settings
from app.core.exceptions import error_body
from app.core.metrics import RATE_LIMITED
from app.core.security import decode_token

log = structlog.get_logger("rate_limit")

AUTH_PATHS = {
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/refresh",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
}
INGEST_PATHS = {"/api/v1/temperature/ingest"}

# KEYS[1]=current window key, KEYS[2]=previous window key, ARGV[1]=limit, ARGV[2]=window, ARGV[3]=elapsed fraction
_SLIDING_WINDOW = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local previous = tonumber(redis.call('GET', KEYS[2]) or '0')
local weighted = previous * (1 - tonumber(ARGV[3])) + current
if weighted >= tonumber(ARGV[1]) then
  return {0, math.floor(weighted)}
end
current = redis.call('INCR', KEYS[1])
if current == 1 then redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]) * 2) end
return {1, math.floor(previous * (1 - tonumber(ARGV[3])) + current)}
"""


def _parse(spec: str) -> tuple[int, int]:
    limit, window = spec.split("/", 1)
    return int(limit), int(window)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def _identity(scope: Scope, headers: Headers) -> tuple[str, str, str]:
    """Returns (policy, limit spec, client key)."""
    path = scope["path"]
    client = scope.get("client")
    ip = client[0] if client else "unknown"
    if path in AUTH_PATHS:
        return "auth", settings.RATE_LIMIT_AUTH, f"ip:{ip}"
    if path in INGEST_PATHS:
        device_key = headers.get("x-device-api-key")
        return (
            "ingest",
            settings.RATE_LIMIT_INGEST,
            f"dev:{_digest(device_key)}" if device_key else f"ip:{ip}",
        )
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            return "default", settings.RATE_LIMIT_DEFAULT, f"user:{decode_token(auth[7:])['sub']}"
        except (jwt.PyJWTError, KeyError):
            pass
    api_key = headers.get("x-api-key")
    if api_key:
        return "default", settings.RATE_LIMIT_DEFAULT, f"key:{_digest(api_key)}"
    return "default", settings.RATE_LIMIT_DEFAULT, f"ip:{ip}"


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not settings.RATE_LIMIT_ENABLED
            or not scope["path"].startswith("/api/v1/")
            or scope["path"].startswith(
                ("/api/v1/health", "/api/v1/docs", "/api/v1/openapi", "/api/v1/redoc")
            )
        ):
            await self.app(scope, receive, send)
            return

        policy, spec, key = _identity(scope, Headers(scope=scope))
        limit, window = _parse(spec)
        now = time.time()
        bucket = int(now // window)
        elapsed = (now % window) / window
        redis = redis_module.get_redis_client()
        try:
            allowed, used = await redis.eval(
                _SLIDING_WINDOW,
                2,
                f"rl:{policy}:{key}:{bucket}",
                f"rl:{policy}:{key}:{bucket - 1}",
                limit,
                window,
                elapsed,
            )
        except Exception as exc:  # noqa: BLE001 - fail open, never take the API down with the cache
            log.warning("rate_limit.unavailable", error=str(exc))
            await self.app(scope, receive, send)
            return
        finally:
            await redis.aclose()

        reset_in = max(1, int(window - (now % window)))
        if not allowed:
            RATE_LIMITED.labels(policy=policy).inc()
            body = json.dumps(
                error_body(
                    "RATE_LIMITED",
                    "Too many requests. Slow down and retry later.",
                    {"policy": policy, "limit": limit, "window_seconds": window},
                )
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"retry-after", str(reset_in).encode()),
                        (b"x-ratelimit-limit", str(limit).encode()),
                        (b"x-ratelimit-remaining", b"0"),
                        (b"x-ratelimit-reset", str(reset_in).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        remaining = max(0, limit - int(used))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-RateLimit-Limit"] = str(limit)
                headers["X-RateLimit-Remaining"] = str(remaining)
                headers["X-RateLimit-Reset"] = str(reset_in)
            await send(message)

        await self.app(scope, receive, send_with_headers)
