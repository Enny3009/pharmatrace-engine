"""
Domain exception hierarchy and centralized error handling.

Every error leaving the API uses one envelope:

    {"error": {"code": "INVENTORY_INSUFFICIENT", "message": "...", "details": {}, "request_id": "..."}}
"""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.core.context import request_id_ctx


class DomainError(Exception):
    """Base class for business-rule violations surfaced to API clients."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "DOMAIN_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class ResourceNotFound(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "RESOURCE_NOT_FOUND"


class PermissionDenied(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "PERMISSION_DENIED"


class SeparationOfDutiesViolation(PermissionDenied):
    code = "CANNOT_APPROVE_OWN_WORK"


class AuthenticationFailed(DomainError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "AUTHENTICATION_FAILED"


class InsufficientInventory(DomainError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "INVENTORY_INSUFFICIENT"


class InvalidStateTransition(DomainError):
    status_code = status.HTTP_409_CONFLICT
    code = "INVALID_STATE_TRANSITION"


class ConcurrencyConflict(DomainError):
    status_code = status.HTTP_409_CONFLICT
    code = "CONCURRENCY_CONFLICT"


class DuplicateRequest(DomainError):
    status_code = status.HTTP_409_CONFLICT
    code = "DUPLICATE_REQUEST"


class BatchNotAvailable(DomainError):
    status_code = status.HTTP_409_CONFLICT
    code = "BATCH_NOT_AVAILABLE"


class ExpiredBatch(BatchNotAvailable):
    code = "BATCH_EXPIRED"


class QuarantinedBatch(BatchNotAvailable):
    code = "BATCH_QUARANTINED"


class ApprovalRequired(DomainError):
    status_code = status.HTTP_409_CONFLICT
    code = "APPROVAL_REQUIRED"


class ComplianceViolation(DomainError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "COMPLIANCE_VIOLATION"


class RateLimited(DomainError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "RATE_LIMITED"


_STATUS_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "RESOURCE_NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    503: "SERVICE_UNAVAILABLE",
}


def error_body(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "request_id": request_id_ctx.get() or None,
        }
    }


def _json(
    status_code: int, body: dict[str, Any], headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=body, headers=headers)


async def _domain_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    return _json(exc.status_code, error_body(exc.code, exc.message, exc.details))


async def _http_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    code = _STATUS_CODES.get(
        exc.status_code, HTTPStatus(exc.status_code).phrase.upper().replace(" ", "_")
    )
    message = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    details = exc.detail if isinstance(exc.detail, dict) else {}
    return _json(
        exc.status_code, error_body(code, message, details), headers=getattr(exc, "headers", None)
    )


async def _validation_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = [
        {
            "field": ".".join(str(p) for p in err.get("loc", [])),
            "message": err.get("msg"),
            "type": err.get("type"),
        }
        for err in exc.errors()
    ]
    return _json(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        error_body("VALIDATION_ERROR", "Request payload failed validation.", {"errors": errors}),
    )


async def _stale_handler(_: Request, __: Exception) -> JSONResponse:
    return _json(
        status.HTTP_409_CONFLICT,
        error_body(
            "CONCURRENCY_CONFLICT",
            "The record was modified by another transaction (optimistic version check failed). Re-read and retry.",
        ),
    )


async def _integrity_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, IntegrityError)
    constraint = getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)
    return _json(
        status.HTTP_409_CONFLICT,
        error_body(
            "INTEGRITY_CONSTRAINT_VIOLATION",
            "The operation violates a database integrity constraint.",
            {"constraint": constraint} if constraint else {},
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_handler)
    app.add_exception_handler(HTTPException, _http_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StaleDataError, _stale_handler)
    app.add_exception_handler(IntegrityError, _integrity_handler)
