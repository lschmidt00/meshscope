"""Logging-Konfiguration.

Eigenschaften:

* **stdout bleibt frei** – er ist für den Start-Handshake mit der Tauri-Shell reserviert.
  Konsolen-Logs gehen deshalb nach stderr.
* **Rotierende Logdatei** im JSON-Lines-Format unter ``<data_dir>/logs/fmo.log``.
* **Secret-Redaction**: Passwörter, Tokens, Session-IDs und Authorization-Header werden
  maskiert, bevor ein Datensatz einen Handler erreicht.
* **Request-Korrelation**: jede Zeile trägt die ``request_id`` der aktuellen HTTP-Anfrage.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from fmo.core.config import Settings

REDACTED: Final = "***"

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Attribute, die jeder LogRecord standardmäßig besitzt; alles andere gilt als "extra".
_STANDARD_RECORD_ATTRS: Final = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()
    | {"message", "asctime", "color_message"}  # color_message: ANSI-Duplikat von Uvicorn
)

_SENSITIVE_KEY_PATTERN: Final = re.compile(
    r"(pass(word|wd)?|secret|token|sid|api[_-]?key|authorization|credential)", re.IGNORECASE
)

_REDACTION_PATTERNS: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    # Authorization: Bearer xyz / Digest username="…", response="…"
    (
        re.compile(r"(?i)(authorization\s*[:=]\s*)(bearer|basic|digest)\s+[^\s,;]+(.*)$"),
        rf"\1\2 {REDACTED}",
    ),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {REDACTED}"),
    # key=value, key: value, "key": "value"
    (
        re.compile(
            r"""(?ix)
            (["']?\b(?:password|passwd|pwd|secret|token|api[_-]?key|sid)\b["']?\s*[:=]\s*)
            (["']?)([^"'\s,;&}]+)(["']?)
            """
        ),
        rf"\1\2{REDACTED}\4",
    ),
)


def redact(text: str) -> str:
    """Maskiert bekannte Geheimnis-Muster in einem Freitext."""
    for pattern, replacement in _REDACTION_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _redact_value(key: str, value: Any) -> Any:
    if _SENSITIVE_KEY_PATTERN.search(key):
        return REDACTED
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {str(k): _redact_value(str(k), v) for k, v in value.items()}
    return value


class RedactionFilter(logging.Filter):
    """Maskiert Geheimnisse in Nachricht, Argumenten und Extra-Feldern."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            message = str(record.msg)
        record.msg = redact(message)
        record.args = None
        for key, value in list(vars(record).items()):
            if key not in _STANDARD_RECORD_ATTRS:
                setattr(record, key, _redact_value(key, value))
        return True


class RequestIdFilter(logging.Filter):
    """Ergänzt jeden Datensatz um die Request-ID der aktuellen Anfrage."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    """Formatiert Datensätze als einzeilige JSON-Objekte (JSON Lines)."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_RECORD_ATTRS and value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        if record.stack_info:
            payload["stack"] = redact(self.formatStack(record.stack_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    """Gut lesbares Format für Entwicklung."""

    def __init__(self) -> None:
        super().__init__(
            fmt="%(asctime)s %(levelname)-8s %(name)s [%(request_id)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    def format(self, record: logging.LogRecord) -> str:
        if getattr(record, "request_id", None) is None:
            record.request_id = "-"
        text = super().format(record)
        return redact(text) if record.exc_info else text


def configure_logging(settings: Settings) -> None:
    """Initialisiert das Root-Logging. Mehrfacher Aufruf ersetzt die Handler (idempotent)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(settings.log_level)

    filters: list[logging.Filter] = [RequestIdFilter(), RedactionFilter()]

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(JsonFormatter() if settings.console_logs_as_json else ConsoleFormatter())
    for log_filter in filters:
        console.addFilter(log_filter)
    root.addHandler(console)

    if settings.log_file_enabled:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            settings.log_dir / "fmo.log",
            maxBytes=settings.log_file_max_bytes,
            backupCount=settings.log_file_backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(JsonFormatter())
        for log_filter in filters:
            file_handler.addFilter(log_filter)
        root.addHandler(file_handler)

    # Uvicorn-Logger in unsere Handler leiten; Access-Logs schreibt unsere Middleware selbst.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True

    sqlalchemy_level = logging.INFO if settings.db_echo else logging.WARNING
    logging.getLogger("sqlalchemy.engine").setLevel(sqlalchemy_level)
    # Alembic protokolliert bei jeder Revisionsabfrage (z. B. im Health-Check) auf INFO.
    logging.getLogger("alembic.runtime.migration").setLevel(logging.WARNING)
    quiet_third_party_loggers()


def quiet_third_party_loggers() -> None:
    """Begrenzt Logger von Drittbibliotheken.

    ``fritzconnection`` meldet Verbindungsfehler selbst auf ERROR (doppelt zu unseren
    aussagekräftigeren Meldungen) und kann im DEBUG-Modus SOAP-Inhalte protokollieren.
    Er wird daher unabhängig vom Log-Level auf CRITICAL begrenzt.
    """
    logging.getLogger("fritzconnection").setLevel(logging.CRITICAL)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
