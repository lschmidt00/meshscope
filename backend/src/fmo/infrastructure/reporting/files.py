"""Ablage der Berichtsdateien im Berichtsverzeichnis des Benutzers."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Final

from fmo.core.errors import NotFoundError, ValidationError

_SAFE_NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")


class LocalReportFileStore:
    """Implementiert ``ReportFileStorePort``.

    Erlaubt nur einfache Dateinamen (keine Pfade), damit ein manipulierter Datenbankeintrag
    keine Dateien außerhalb des Berichtsverzeichnisses lesen oder löschen kann. Geschrieben
    wird atomar (temporäre Datei + Umbenennen).
    """

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def _path(self, name: str) -> Path:
        if not _SAFE_NAME.fullmatch(name) or ".." in name:
            raise ValidationError("Ungültiger Dateiname für einen Bericht.", details={"name": name})
        return self._directory / name

    def write(self, name: str, content: bytes) -> None:
        target = self._path(name)
        self._directory.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._directory, prefix=".tmp-", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            Path(tmp).replace(target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def read(self, name: str) -> bytes:
        path = self._path(name)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise NotFoundError(
                "Die Berichtsdatei existiert nicht mehr.", details={"name": name}
            ) from exc

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
