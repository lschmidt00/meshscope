"""ASGI-Middleware für Request-Korrelation und Zugriffsprotokoll.

Als reine ASGI-Middleware implementiert (statt ``BaseHTTPMiddleware``), damit Streaming-
Antworten und WebSockets später unverändert funktionieren.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Final

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fmo.api.errors import PROBLEM_MEDIA_TYPE, problem_body
from fmo.core.errors import AppError
from fmo.core.logging import request_id_var

logger = logging.getLogger("fmo.access")

REQUEST_ID_HEADER: Final = "x-request-id"
_VALID_REQUEST_ID: Final = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QUIET_PATHS: Final = frozenset({"/api/v1/health"})


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = _header(scope, REQUEST_ID_HEADER)
        request_id = (
            incoming if incoming and _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        )
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            logger.exception(
                "Unerwarteter Fehler bei %s %s", scope.get("method", "-"), scope.get("path", "")
            )
            if response_started:
                raise
            await _send_internal_error(send_wrapper, instance=scope.get("path", ""))
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            path: str = scope.get("path", "")
            level = logging.DEBUG if path in _QUIET_PATHS else logging.INFO
            logger.log(
                level,
                "%s %s -> %s (%.1f ms)",
                scope.get("method", "-"),
                path,
                status_code,
                duration_ms,
                extra={"http_status": status_code, "duration_ms": duration_ms},
            )
            request_id_var.reset(token)


def _header(scope: Scope, name: str) -> str | None:
    target = name.encode("latin-1")
    for key, value in scope.get("headers", []):
        if key.lower() == target:
            return str(value.decode("latin-1"))
    return None


async def _send_internal_error(send: Send, *, instance: str) -> None:
    """Sendet eine generische 500-Antwort ohne interne Details preiszugeben."""
    body = json.dumps(
        problem_body(
            status=500, code=AppError.code, detail=AppError.default_message, instance=instance
        ),
        ensure_ascii=False,
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 500,
            "headers": [
                (b"content-type", PROBLEM_MEDIA_TYPE.encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
