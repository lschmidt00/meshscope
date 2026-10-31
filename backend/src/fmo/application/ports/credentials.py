"""Port für die sichere Ablage von Zugangsdaten."""

from __future__ import annotations

from typing import Protocol

from fmo.domain.models import Credentials


class CredentialStorePort(Protocol):
    def save(self, ref: str, credentials: Credentials) -> None: ...

    def load(self, ref: str) -> Credentials | None: ...

    def delete(self, ref: str) -> None:
        """Entfernt einen Eintrag; kein Fehler, wenn er nicht existiert."""
        ...
