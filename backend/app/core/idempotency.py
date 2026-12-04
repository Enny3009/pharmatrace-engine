"""
Idempotency-Key support for every mutating endpoint (POST / PUT / PATCH / DELETE).

Clients send ``Idempotency-Key: <unique-string>``. The middleware then guarantees:

* **First request** - executed normally; the response (status + JSON body) is persisted in
  ``idempotency_keys`` scoped to the caller's organization for 24 hours.
* **Retry with the same key and same payload** - the stored response is replayed without
  re-executing business logic (header ``Idempotent-Replayed: true``). No double stock issue,
  no duplicate PO, no duplicate receipt.
* **Same key, different payload** - rejected with ``422 IDEMPOTENCY_KEY_REUSED``.
* **Same key while the first request is still running** - rejected with
  ``409 IDEMPOTENCY_REQUEST_IN_PROGRESS`` (guarded by a Redis ``SET NX`` in-flight marker).

Implemented as pure ASGI middleware so it covers all routes uniformly instead of relying on
each endpoint remembering to opt in.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import database as db_module
from app.core import redis as redis_module
from app.core.exceptions import error_body
from app.core.security import decode_token
from app.models.idempotency import IdempotencyKey

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
IDEMPOTENCY_TTL = timedelta(hours=24)
IN_FLIGHT_TTL_SECONDS = 60
MAX_KEY_LENGTH = 255

_RELEASE_IF_OWNER = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""


def _organization_from_headers(headers: Headers) -> uuid.UUID | None:
    auth = headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        payload = decode_token(auth.split(" ", 1)[1])
        return uuid.UUID(payload["org_id"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


async def _send_json(
    send: Send,
    status_code: int,
    body: dict[str, Any],
    extra: list[tuple[bytes, bytes]] | None = None,
) -> None:
    raw = json.dumps(body).encode("utf-8")
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]
    headers.extend(extra or [])
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": raw})


class IdempotencyMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in MUTATING_METHODS:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        key = headers.get("idempotency-key")
        org_id = _organization_from_headers(headers) if key else None
        if not key or org_id is None:
            # No key, or unauthenticated (auth layer will reject): process normally.
            await self.app(scope, receive, send)
            return

        if len(key) > MAX_KEY_LENGTH:
            await _send_json(
                send,
                400,
                error_body(
                    "IDEMPOTENCY_KEY_INVALID", "Idempotency-Key must be at most 255 characters."
                ),
            )
            return

        # Buffer the request body so it can be hashed and then replayed to the app.
        chunks: list[bytes] = []
        more = True
        while more:
            message = await receive()
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)

        path = scope["path"]
        method = scope["method"]
        request_hash = hashlib.sha256(
            method.encode() + b" " + path.encode() + b"\n" + body
        ).hexdigest()
        now = datetime.now(UTC)

        # 1. Fast path: replay a completed request without touching Redis.
        if await self._try_replay(send, org_id, key, request_hash, now):
            return

        # 2. Claim the key for this in-flight request (owner token so we only ever
        #    release our own claim).
        redis = redis_module.get_redis_client()
        lock_key = f"idem:{org_id}:{hashlib.sha256(key.encode()).hexdigest()}"
        lock_token = uuid.uuid4().hex
        acquired = False
        try:
            acquired = bool(
                await redis.set(lock_key, lock_token, nx=True, ex=IN_FLIGHT_TTL_SECONDS)
            )
            # Re-check after claiming: a request that finished between our fast-path read
            # and the claim has already stored its response - replay it, never re-execute.
            if acquired and await self._try_replay(send, org_id, key, request_hash, now):
                return
            if not acquired:
                await _send_json(
                    send,
                    409,
                    error_body(
                        "IDEMPOTENCY_REQUEST_IN_PROGRESS",
                        "A request with this Idempotency-Key is still being processed. Retry shortly.",
                    ),
                )
                return

            # 3. Execute the request, capturing the response.
            body_sent = False

            async def replay_receive() -> Message:
                nonlocal body_sent
                if not body_sent:
                    body_sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()

            captured: dict[str, Any] = {"status": 500, "body": b"", "content_type": b""}

            async def capture_send(message: Message) -> None:
                if message["type"] == "http.response.start":
                    captured["status"] = message["status"]
                    for name, value in message.get("headers", []):
                        if name.lower() == b"content-type":
                            captured["content_type"] = value
                elif message["type"] == "http.response.body":
                    captured["body"] += message.get("body", b"")
                await send(message)

            await self.app(scope, replay_receive, capture_send)

            # 4. Persist non-5xx JSON responses (5xx are transient and safe to retry).
            status_code: int = captured["status"]
            if status_code < 500 and captured["content_type"].startswith(b"application/json"):
                try:
                    response_body = json.loads(captured["body"] or b"null")
                except ValueError:
                    return
                if not isinstance(response_body, dict):
                    return
                async with db_module.AsyncSessionLocal() as session:
                    await session.execute(
                        insert(IdempotencyKey)
                        .values(
                            id=uuid.uuid4(),
                            organization_id=org_id,
                            idempotency_key=key,
                            request_method=method,
                            request_path=path,
                            request_hash=request_hash,
                            response_status=status_code,
                            response_body=response_body,
                            created_at=now,
                            expires_at=now + IDEMPOTENCY_TTL,
                        )
                        .on_conflict_do_nothing(constraint="uq_idempotency_org_key")
                    )
                    await session.commit()
        finally:
            try:
                if acquired:
                    await redis.eval(_RELEASE_IF_OWNER, 1, lock_key, lock_token)
            finally:
                await redis.aclose()

    @staticmethod
    async def _try_replay(
        send: Send, org_id: uuid.UUID, key: str, request_hash: str, now: datetime
    ) -> bool:
        """Replays a stored response (or rejects key reuse). Returns True if a response was sent."""
        async with db_module.AsyncSessionLocal() as session:
            existing = (
                await session.execute(
                    select(IdempotencyKey).where(
                        IdempotencyKey.organization_id == org_id,
                        IdempotencyKey.idempotency_key == key,
                    )
                )
            ).scalar_one_or_none()

            if existing is not None and existing.expires_at <= now:
                await session.execute(
                    delete(IdempotencyKey).where(IdempotencyKey.id == existing.id)
                )
                await session.commit()
                existing = None

        if existing is None:
            return False

        if existing.request_hash != request_hash:
            await _send_json(
                send,
                422,
                error_body(
                    "IDEMPOTENCY_KEY_REUSED",
                    "This Idempotency-Key was already used with a different request.",
                    {"original_path": existing.request_path},
                ),
            )
            return True

        await _send_json(
            send,
            existing.response_status,
            existing.response_body,
            extra=[(b"idempotent-replayed", b"true")],
        )
        return True
