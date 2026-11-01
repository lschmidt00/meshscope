"""Schutz vor Logaufrufen, die zur Laufzeit abstürzen.

``logging`` wirft ``KeyError``, wenn ein Feld in ``extra=`` einen Namen trägt, den ``LogRecord``
selbst verwendet (z. B. ``created``, ``message``, ``module``). Der Fehler tritt nur auf, wenn
das Log-Level die Zeile tatsächlich erzeugt – in Produktion (INFO) also, im Test sonst nicht.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src" / "fmo"
RESERVED = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


def _extra_keys() -> list[tuple[Path, int, str]]:
    found: list[tuple[Path, int, str]] = []
    for path in SOURCE_ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg == "extra" and isinstance(keyword.value, ast.Dict):
                    for key in keyword.value.keys:
                        if isinstance(key, ast.Constant) and isinstance(key.value, str):
                            found.append((path, key.lineno, key.value))
    return found


def test_extra_fields_do_not_shadow_log_record_attributes() -> None:
    extras = _extra_keys()
    assert extras, "keine extra-Felder gefunden – Suchpfad prüfen"
    clashes = [
        f"{path.relative_to(SOURCE_ROOT)}:{line} → {key!r}"
        for path, line, key in extras
        if key in RESERVED
    ]
    assert clashes == [], "Reservierte LogRecord-Namen in extra=: " + ", ".join(clashes)


def test_reserved_names_include_known_offenders() -> None:
    assert {"created", "message", "module", "name", "msg"} <= RESERVED
