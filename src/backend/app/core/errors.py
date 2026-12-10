"""Uniform API error envelope: ``{code, message, request_id}``.

All errors returned by the API use the same shape (see
``contracts/openapi.yaml`` → ``Problem``). Server-side details — DSNs,
exception text, validation input — are never echoed to the client.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger("app.errors")

_HTTP_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    502: "PROVIDER_ERROR",
    503: "SERVICE_UNAVAILABLE",
}


class AppError(Exception):
    """Base class for expected, mapped application errors."""

    def __init__(
        self,
        message: str = "Bad request",
        *,
        code: str = "BAD_REQUEST",
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class Unauthorized(AppError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, code="UNAUTHORIZED", status_code=401)


class Forbidden(AppError):
    def __init__(self, message: str = "Not permitted") -> None:
        super().__init__(message, code="FORBIDDEN", status_code=403)


class NotFound(AppError):
    def __init__(self, message: str = "Not found") -> None:
        super().__init__(message, code="NOT_FOUND", status_code=404)


class Conflict(AppError):
    def __init__(self, message: str = "Conflict") -> None:
        super().__init__(message, code="CONFLICT", status_code=409)


class ServiceUnavailable(AppError):
    def __init__(self, message: str = "Service unavailable") -> None:
        super().__init__(message, code="SERVICE_UNAVAILABLE", status_code=503)


def _request_id(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None) or get_request_id()
    return request_id or "-"


def _problem(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    response_headers = {REQUEST_ID_HEADER: request_id}
    if headers:
        response_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "request_id": request_id},
        headers=response_headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register handlers so every failure uses the uniform envelope."""

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = _request_id(request)
        if exc.status_code >= 500:
            logger.error(
                "request_failed",
                extra={
                    "request_id": request_id,
                    "status": exc.status_code,
                    "error_code": exc.code,
                    "error_type": type(exc).__name__,
                },
            )
        else:
            logger.info(
                "request_rejected",
                extra={
                    "request_id": request_id,
                    "status": exc.status_code,
                    "error_code": exc.code,
                },
            )
        return _problem(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        # Log the location/type only: validation input may contain secrets.
        logged = [
            {
                "loc": ".".join(str(part) for part in error.get("loc", ())),
                "type": error.get("type", "unknown"),
            }
            for error in errors
        ]
        logger.info(
            "request_validation_failed",
            extra={
                "request_id": _request_id(request),
                "status": 422,
                "error_type": "RequestValidationError",
                "error_count": len(logged),
            },
        )
        return _problem(
            request,
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request validation failed",
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status = exc.status_code
        code = _HTTP_ERROR_CODES.get(status, "HTTP_ERROR")
        if status >= 500:
            message = "Service unavailable" if status == 503 else "Internal server error"
        elif isinstance(exc.detail, str) and exc.detail:
            message = exc.detail
        else:
            message = code.replace("_", " ").capitalize()
        return _problem(
            request,
            status_code=status,
            code=code,
            message=message,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled_exception",
            extra={
                "request_id": _request_id(request),
                "status": 500,
                "error_code": "INTERNAL_ERROR",
                "error_type": type(exc).__name__,
            },
        )
        return _problem(
            request,
            status_code=500,
            code="INTERNAL_ERROR",
            message="Internal server error",
        )
