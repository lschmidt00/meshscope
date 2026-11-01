"""Einstiegspunkt des Backends (``fmo-backend``).

Start-Handshake mit der Tauri-Shell (siehe docs/01-systemplanung.md, 3.3):

1. Die Shell startet ``fmo-backend --port 0`` und erzeugt optional einen Token, den sie
   per stdin übergibt (``--token-stdin``). Ohne Token erzeugt das Backend selbst einen.
2. Das Backend bindet den Socket **vor** dem Start von Uvicorn, damit der vom
   Betriebssystem gewählte Port feststeht.
3. Es schreibt genau eine JSON-Zeile nach stdout, z. B.
   ``{"event": "ready", "host": "127.0.0.1", "port": 53127}`` – bei selbst erzeugtem
   Token zusätzlich ``"token"``. stdout wird danach nicht mehr verwendet.
4. Die Shell pollt ``GET /api/v1/health`` bis ``status == "ok"`` (Migrationen erledigt).

Mit ``--exit-with-parent`` beendet sich das Backend geordnet, sobald stdin geschlossen wird –
also wenn die Shell endet oder abstürzt. Das ist unter Windows wichtig: Beim Beenden eines
PyInstaller-Einzeldatei-Programms wird nur dessen Startprozess beendet, nicht der eigentliche
Python-Prozess. Dieser erbt aber die stdin-Pipe und erkennt so das Ende der Shell.
"""

from __future__ import annotations

import argparse
import json
import logging
import socket
import sys
import threading
from collections.abc import Callable, Sequence
from typing import Any, BinaryIO, TextIO

import uvicorn
from pydantic import SecretStr
from pydantic import ValidationError as PydanticValidationError

from fmo import __version__
from fmo.api.app import create_app
from fmo.api.security import generate_api_token
from fmo.core.config import Settings
from fmo.core.logging import configure_logging

logger = logging.getLogger(__name__)

EXIT_CONFIG_ERROR = 2


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fmo-backend", description="FRITZ! Mesh Optimizer Backend"
    )
    parser.add_argument("--host", help="Bind-Adresse (Standard: 127.0.0.1)")
    parser.add_argument("--port", type=int, help="TCP-Port, 0 = automatisch (Standard)")
    parser.add_argument("--data-dir", help="Datenverzeichnis (Standard: plattformüblich)")
    parser.add_argument("--log-level", help="CRITICAL, ERROR, WARNING, INFO oder DEBUG")
    parser.add_argument(
        "--token-stdin",
        action="store_true",
        help="API-Token als erste Zeile von stdin lesen (empfohlen für die Desktop-Shell)",
    )
    parser.add_argument(
        "--exit-with-parent",
        action="store_true",
        help="Beenden, sobald stdin geschlossen wird (Desktop-Shell beendet oder abgestürzt)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def settings_from_args(args: argparse.Namespace) -> Settings:
    overrides: dict[str, Any] = {}
    for arg_name, field_name in (
        ("host", "host"),
        ("port", "port"),
        ("data_dir", "data_dir"),
        ("log_level", "log_level"),
    ):
        value = getattr(args, arg_name)
        if value is not None:
            overrides[field_name] = value
    return Settings(**overrides)


def resolve_api_token(
    settings: Settings, *, token_stdin: bool, stdin: TextIO = sys.stdin
) -> tuple[SecretStr, bool]:
    """Ermittelt den API-Token.

    Returns:
        Tupel aus Token und dem Flag, ob er hier erzeugt wurde (und daher im Handshake
        an die Shell übermittelt werden muss).
    """
    if token_stdin:
        line = stdin.readline().strip()
        if len(line) < 32:  # noqa: PLR2004
            msg = "Über stdin übergebener Token ist leer oder kürzer als 32 Zeichen."
            raise ValueError(msg)
        return SecretStr(line), False
    if settings.api_token is not None:
        return settings.api_token, False
    return SecretStr(generate_api_token()), True


def bind_socket(host: str, port: int) -> socket.socket:
    """Bindet einen TCP-Socket. Port 0 lässt das Betriebssystem einen freien Port wählen."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    if sys.platform != "win32":
        # Unter Windows erlaubt SO_REUSEADDR das Kapern belegter Ports – dort nicht setzen.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.set_inheritable(True)
    return sock


def watch_parent(stream: BinaryIO, on_exit: Callable[[], None]) -> threading.Thread:
    """Ruft ``on_exit`` auf, sobald ``stream`` (stdin) das Dateiende erreicht."""

    def wait_for_eof() -> None:
        try:
            while stream.read(4096):
                pass  # weitere Eingaben werden ignoriert
        except (OSError, ValueError):
            pass  # Pipe defekt oder geschlossen – ebenfalls beenden
        logger.info("stdin geschlossen – Desktop-Shell beendet, Backend fährt herunter")
        on_exit()

    thread = threading.Thread(target=wait_for_eof, name="parent-watch", daemon=True)
    thread.start()
    return thread


def ready_message(host: str, port: int, generated_token: SecretStr | None) -> str:
    payload: dict[str, Any] = {"event": "ready", "host": host, "port": port, "version": __version__}
    if generated_token is not None:
        payload["token"] = generated_token.get_secret_value()
    return json.dumps(payload)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        settings = settings_from_args(args)
        token, generated = resolve_api_token(settings, token_stdin=args.token_stdin)
    except (PydanticValidationError, ValueError) as exc:
        print(f"Konfigurationsfehler: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR

    configure_logging(settings)
    app = create_app(settings, api_token=token)

    sock = bind_socket(settings.host, settings.port)
    host, port = sock.getsockname()[:2]
    if host not in {"127.0.0.1", "::1", "localhost"}:
        logger.warning(
            "Backend lauscht nicht nur auf Loopback (%s) – nur für Tests empfohlen", host
        )

    sys.stdout.write(ready_message(host, port, token if generated else None) + "\n")
    sys.stdout.flush()

    config = uvicorn.Config(
        app,
        log_config=None,
        access_log=False,
        lifespan="on",
        server_header=False,
        proxy_headers=False,
    )
    server = uvicorn.Server(config)
    if args.exit_with_parent:

        def request_exit() -> None:
            server.should_exit = True

        watch_parent(sys.stdin.buffer, request_exit)
    try:
        server.run(sockets=[sock])
    finally:
        sock.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
