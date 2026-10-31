"""Übersetzung von Ausnahmen in RFC-9457-Problem-Details."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from fmo.core import errors
from fmo.core.logging import request_id_var

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE: Final = "application/problem+json"
PROBLEM_TYPE_PREFIX: Final = "urn:fmo:problem:"

STATUS_BY_ERROR: Final[dict[type[errors.AppError], int]] = {
    errors.ValidationError: HTTPStatus.UNPROCESSABLE_ENTITY,
    errors.AuthenticationError: HTTPStatus.UNAUTHORIZED,
    errors.NotFoundError: HTTPStatus.NOT_FOUND,
    errors.ConflictError: HTTPStatus.CONFLICT,
    errors.DeviceUnreachableError: HTTPStatus.BAD_GATEWAY,
    errors.DeviceAuthenticationError: HTTPStatus.BAD_GATEWAY,
    errors.PersistenceError: HTTPStatus.SERVICE_UNAVAILABLE,
    errors.ConfigurationError: HTTPStatus.INTERNAL_SERVER_ERROR,
}


def status_for(error: errors.AppError) -> int:
    for cls in type(error).__mro__:
        if cls in STATUS_BY_ERROR:
            return STATUS_BY_ERROR[cls]
    return HTTPStatus.INTERNAL_SERVER_ERROR


def problem_body(
    *, status: int, code: str, detail: str, instance: str, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Baut ein Problem-Details-Objekt (RFC 9457) inkl. Korrelations-ID."""
    body: dict[str, Any] = {
        "type": f"{PROBLEM_TYPE_PREFIX}{code}",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "instance": instance,
        "code": code,
        "request_id": request_id_var.get(),
    }
    if extra:
        body.update(extra)
    return body


def problem_response(
    request: Request,
    *,
    status: int,
    code: str,
    detail: str,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = problem_body(
        status=status, code=code, detail=detail, instance=request.url.path, extra=extra
    )
    return JSONResponse(body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, errors.AppError)  # noqa: S101 - durch Registrierung garantiert
    status = status_for(exc)
    log = logger.error if status >= HTTPStatus.INTERNAL_SERVER_ERROR else logger.info
    log("Anfrage mit Fehler beendet: %s", exc.code, extra={"error_code": exc.code})
    headers = {"WWW-Authenticate": "Bearer"} if status == HTTPStatus.UNAUTHORIZED else None
    extra = {"details": exc.details} if exc.details else None
    return problem_response(
        request, status=status, code=exc.code, detail=exc.message, extra=extra, headers=headers
    )


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Eingabewerte ("input") werden bewusst nicht zurückgegeben: sie könnten Passwörter enthalten.
    issues = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
        for err in exc.errors()
    ]
    return problem_response(
        request,
        status=HTTPStatus.UNPROCESSABLE_ENTITY,
        code=errors.ValidationError.code,
        detail="Die Anfrage enthält ungültige Daten.",
        extra={"errors": issues},
    )


async def _handle_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    status = exc.status_code
    code = (
        HTTPStatus(status).name.lower() if status in HTTPStatus._value2member_map_ else "http_error"
    )
    detail = exc.detail if isinstance(exc.detail, str) else HTTPStatus(status).phrase
    return problem_response(
        request, status=status, code=code, detail=detail, headers=dict(exc.headers or {})
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(errors.AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    # Unerwartete Ausnahmen behandelt RequestContextMiddleware (fmo.api.middleware).
