"""Rauchtest für das gebündelte Backend (Tauri-Sidecar), nur Standardbibliothek.

Prüft genau den Ablauf der Desktop-Shell:

1. Start mit ``--port 0 --token-stdin --exit-with-parent``, Token über stdin
2. Start-Meldung auf stdout (ohne Token, da er von außen kam)
3. ``/api/v1/health`` meldet ``ok`` (Datenbank angelegt, Migrationen auf dem neuesten Stand)
4. geschützte Endpunkte verlangen den Token
5. nach dem Schließen von stdin beendet sich das Backend geordnet (Exit-Code 0)

Aufruf: ``python scripts/smoke_sidecar.py <Pfad zu fmo-backend[.exe]>``
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

READY_TIMEOUT_S = 90
EXIT_TIMEOUT_S = 20


def fail(message: str, stderr_lines: list[str]) -> None:
    print(f"FEHLER: {message}", file=sys.stderr)
    for line in stderr_lines[-15:]:
        print(f"  | {line}", file=sys.stderr)
    sys.exit(1)


def request(url: str, token: str | None) -> tuple[int, dict[str, object] | None]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as error:
        return error.code, None


def main(binary: Path) -> None:
    token = secrets.token_hex(32)
    stderr_lines: list[str] = []
    with tempfile.TemporaryDirectory(prefix="fmo-smoke-") as data_dir:
        started = time.monotonic()
        process = subprocess.Popen(
            [str(binary), "--port", "0", "--token-stdin", "--exit-with-parent",
             "--data-dir", data_dir],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        assert process.stdin and process.stdout and process.stderr
        # stderr laufend lesen, sonst kann die Pipe volllaufen (wie in der Shell).
        drain = threading.Thread(
            target=lambda: stderr_lines.extend(line.rstrip() for line in process.stderr),  # type: ignore[union-attr]
            daemon=True,
        )
        drain.start()
        process.stdin.write(token + "\n")
        process.stdin.flush()

        line_holder: list[str] = []
        reader = threading.Thread(
            target=lambda: line_holder.append(process.stdout.readline()),  # type: ignore[union-attr]
            daemon=True,
        )
        reader.start()
        reader.join(READY_TIMEOUT_S)
        if not line_holder or not line_holder[0]:
            process.kill()
            fail(f"keine Startmeldung innerhalb von {READY_TIMEOUT_S} s", stderr_lines)
        ready = json.loads(line_holder[0])
        if ready.get("event") != "ready" or "token" in ready:
            fail(f"unerwartete Startmeldung: {ready}", stderr_lines)
        print(f"Startmeldung nach {time.monotonic() - started:.1f} s: {ready}")

        base = f"http://{ready['host']}:{ready['port']}/api/v1"
        deadline = time.monotonic() + 30
        health: dict[str, object] | None = None
        while time.monotonic() < deadline:
            try:
                status, health = request(f"{base}/health", None)
                if status == 200 and health and health.get("status") == "ok":
                    break
            except OSError:
                pass
            time.sleep(0.2)
        else:
            fail(f"Health-Check nicht ok: {health}", stderr_lines)
        print(f"Health: {health}")

        status, info = request(f"{base}/system/info", token)
        if status != 200 or not info or info.get("schema_revision") != info.get("schema_head"):
            fail(f"/system/info: {status} {info}", stderr_lines)
        print(f"Version {info['version']}, Schema {info['schema_revision']}")
        status, _ = request(f"{base}/system/info", None)
        if status != 401:
            fail(f"ohne Token erwartet 401, erhalten {status}", stderr_lines)
        status, networks = request(f"{base}/networks", token)
        if status != 200 or networks != []:
            fail(f"/networks: {status} {networks}", stderr_lines)

        closed = time.monotonic()
        process.stdin.close()
        try:
            code = process.wait(EXIT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            process.kill()
            fail(f"Backend hat sich {EXIT_TIMEOUT_S} s nach Schließen von stdin nicht beendet",
                 stderr_lines)
        if code != 0:
            fail(f"Exit-Code {code}", stderr_lines)
        print(f"Nach Schließen von stdin beendet in {time.monotonic() - closed:.1f} s (Exit 0)")
        drain.join(5)
    print("Rauchtest bestanden.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(Path(sys.argv[1]))
