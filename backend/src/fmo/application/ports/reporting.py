"""Ports für Berichtserzeugung und -ablage."""

from __future__ import annotations

from typing import Protocol

from fmo.domain.reporting import ReportData


class ReportRendererPort(Protocol):
    media_type: str
    file_extension: str

    def render(self, report: ReportData) -> bytes:
        """Erzeugt das fertige Dokument (z. B. PDF) als Bytes."""
        ...


class ReportFileStorePort(Protocol):
    """Ablage der Berichtsdateien; Namen sind einfache Dateinamen ohne Pfadanteile."""

    def write(self, name: str, content: bytes) -> None: ...

    def read(self, name: str) -> bytes:
        """Raises:
        NotFoundError: Datei existiert nicht (mehr).
        """
        ...

    def delete(self, name: str) -> None:
        """Entfernt die Datei; kein Fehler, wenn sie nicht existiert."""
        ...
