from __future__ import annotations

import io
import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from pydantic import SecretStr

from fmo import main as main_module
from fmo.core.config import Settings


def test_arg_overrides_are_applied(tmp_path: Path) -> None:
    args = main_module.build_arg_parser().parse_args(
        ["--port", "9000", "--data-dir", str(tmp_path), "--log-level", "debug"]
    )
    settings = main_module.settings_from_args(args)
    assert settings.port == 9000
    assert settings.data_dir == tmp_path
    assert settings.log_level == "DEBUG"
    assert settings.host == "127.0.0.1"


def test_token_from_stdin(tmp_path: Path) -> None:
    token, generated = main_module.resolve_api_token(
        Settings(data_dir=tmp_path), token_stdin=True, stdin=io.StringIO("a" * 40 + "\n")
    )
    assert token.get_secret_value() == "a" * 40
    assert generated is False


def test_short_token_from_stdin_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="32 Zeichen"):
        main_module.resolve_api_token(
            Settings(data_dir=tmp_path), token_stdin=True, stdin=io.StringIO("short\n")
        )


def test_token_from_settings(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, api_token=SecretStr("b" * 40))
    token, generated = main_module.resolve_api_token(settings, token_stdin=False)
    assert token.get_secret_value() == "b" * 40
    assert generated is False


def test_token_generated_when_missing(tmp_path: Path) -> None:
    token, generated = main_module.resolve_api_token(Settings(data_dir=tmp_path), token_stdin=False)
    assert generated is True
    assert len(token.get_secret_value()) >= 43


def test_bind_socket_picks_free_port() -> None:
    sock = main_module.bind_socket("127.0.0.1", 0)
    try:
        assert sock.family == socket.AF_INET
        assert sock.getsockname()[1] > 0
    finally:
        sock.close()


def test_ready_message() -> None:
    plain = json.loads(main_module.ready_message("127.0.0.1", 1234, None))
    assert plain["event"] == "ready"
    assert plain["port"] == 1234
    assert "token" not in plain
    with_token = json.loads(main_module.ready_message("127.0.0.1", 1, SecretStr("x" * 40)))
    assert with_token["token"] == "x" * 40


def test_main_reports_config_error(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main_module.main(["--port", "99999"])
    assert exit_code == main_module.EXIT_CONFIG_ERROR
    captured = capsys.readouterr()
    assert "Konfigurationsfehler" in captured.err
    assert captured.out == ""


def test_main_starts_server_and_prints_handshake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ran: dict[str, object] = {}

    def fake_run(self: object, sockets: list[socket.socket]) -> None:
        ran["sockets"] = sockets

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    monkeypatch.setattr(main_module, "configure_logging", lambda _settings: None)

    exit_code = main_module.main(["--data-dir", str(tmp_path)])

    assert exit_code == 0
    handshake = json.loads(capsys.readouterr().out.strip())
    assert handshake["event"] == "ready"
    assert handshake["host"] == "127.0.0.1"
    assert handshake["port"] > 0
    assert len(handshake["token"]) >= 43
    assert len(ran["sockets"]) == 1  # type: ignore[arg-type]


def test_watch_parent_calls_back_on_eof() -> None:
    called = threading.Event()
    thread = main_module.watch_parent(io.BytesIO(b"weitere Eingabe\n"), called.set)
    thread.join(timeout=2)
    assert called.is_set()


def test_watch_parent_treats_broken_pipe_as_exit() -> None:
    class Broken(io.RawIOBase):
        def read(self, size: int = -1) -> bytes:
            raise OSError("Pipe geschlossen")

    called = threading.Event()
    main_module.watch_parent(Broken(), called.set).join(timeout=2)  # type: ignore[arg-type]
    assert called.is_set()


def test_main_exit_with_parent_stops_server_when_stdin_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, bool] = {}

    def fake_run(self: uvicorn.Server, sockets: list[socket.socket]) -> None:
        deadline = time.monotonic() + 2
        while not self.should_exit and time.monotonic() < deadline:
            time.sleep(0.01)
        observed["should_exit"] = self.should_exit

    class FakeStdin:
        buffer = io.BytesIO(b"")

    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    monkeypatch.setattr(main_module, "configure_logging", lambda _settings: None)
    monkeypatch.setattr(sys, "stdin", FakeStdin())

    assert main_module.main(["--data-dir", str(tmp_path), "--exit-with-parent"]) == 0
    assert observed["should_exit"] is True
