from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

from fmo.core.config import Settings
from fmo.core.logging import (
    REDACTED,
    ConsoleFormatter,
    JsonFormatter,
    RedactionFilter,
    RequestIdFilter,
    configure_logging,
    redact,
    request_id_var,
)


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("login password=geheim123 user=admin", "geheim123"),
        ('{"password": "geheim123"}', "geheim123"),
        ("Authorization: Bearer abcdefghijklmnop", "abcdefghijklmnop"),
        ('authorization: Digest username="admin", response="deadbeef"', "deadbeef"),
        ("GET /data.lua?sid=0123456789abcdef&page=chan", "0123456789abcdef"),
        ("token: xyz987654321", "xyz987654321"),
    ],
)
def test_redact_masks_secrets(text: str, secret: str) -> None:
    result = redact(text)
    assert secret not in result
    assert REDACTED in result


def test_redact_keeps_harmless_text() -> None:
    assert redact("FRITZ!Box 7590 an 192.168.178.1 gefunden") == (
        "FRITZ!Box 7590 an 192.168.178.1 gefunden"
    )


def _record(msg: str, *args: object, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, args or None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_redaction_filter_handles_args_and_extras() -> None:
    record = _record("Login mit password=%s", "s3cret", password="s3cret", meta={"token": "abc"})
    assert RedactionFilter().filter(record)
    assert "s3cret" not in record.getMessage()
    assert record.password == REDACTED  # type: ignore[attr-defined]
    assert record.meta == {"token": REDACTED}  # type: ignore[attr-defined]


def test_request_id_filter_uses_context() -> None:
    token = request_id_var.set("req-1")
    try:
        record = _record("x")
        RequestIdFilter().filter(record)
        assert record.request_id == "req-1"  # type: ignore[attr-defined]
    finally:
        request_id_var.reset(token)


def test_json_formatter_outputs_valid_json_with_extras() -> None:
    record = _record("hallo", device="7590")
    record.request_id = "abc"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "hallo"
    assert payload["level"] == "INFO"
    assert payload["device"] == "7590"
    assert payload["request_id"] == "abc"
    assert payload["ts"].endswith("+00:00")


def test_json_formatter_includes_redacted_exception() -> None:
    try:
        raise RuntimeError("password=topsecret")
    except RuntimeError:
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    payload = json.loads(JsonFormatter().format(record))
    assert "topsecret" not in payload["exception"]


def test_console_formatter_without_request_id() -> None:
    text = ConsoleFormatter().format(_record("hallo"))
    assert "[-]" in text
    assert "hallo" in text


def test_configure_logging_writes_redacted_json_file(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, log_level="DEBUG")
    try:
        configure_logging(settings)
        logging.getLogger("fmo.test").info("verbinde mit password=%s", "hunter22")
        for handler in logging.getLogger().handlers:
            handler.flush()
        content = (settings.log_dir / "fmo.log").read_text(encoding="utf-8")
        assert "hunter22" not in content
        line = json.loads(content.strip().splitlines()[-1])
        assert line["logger"] == "fmo.test"
    finally:
        _reset_root_logging()


def test_configure_logging_is_idempotent_and_uses_stderr(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, log_file_enabled=False)
    try:
        configure_logging(settings)
        configure_logging(settings)
        handlers = logging.getLogger().handlers
        assert len(handlers) == 1
        assert isinstance(handlers[0], logging.StreamHandler)
        assert handlers[0].stream is sys.stderr
        assert logging.getLogger("uvicorn.access").disabled
        assert logging.getLogger("fritzconnection").level == logging.CRITICAL
    finally:
        _reset_root_logging()


def _reset_root_logging() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    logging.getLogger("uvicorn.access").disabled = False
