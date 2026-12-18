# app/core/context.py
"""Per-request context (set by middleware, read by audit/logging without threading it through calls)."""

import uuid
from contextvars import ContextVar

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")
client_ip_ctx: ContextVar[str | None] = ContextVar("client_ip", default=None)
user_agent_ctx: ContextVar[str | None] = ContextVar("user_agent", default=None)
# Mutable holder: the outer middleware creates it, an app-level dependency fills in the matched
# route template (only visible inside the router), and the middleware reads it after the response.
route_template_ctx: ContextVar[dict[str, str] | None] = ContextVar("route_template", default=None)


def get_request_id() -> str:
    ctx_val = request_id_ctx.get()
    return ctx_val if ctx_val else str(uuid.uuid4())
