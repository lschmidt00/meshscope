"""Ablage von Zugangsdaten im Credential Store des Betriebssystems.

Windows: Anmeldeinformationsverwaltung (DPAPI-geschützt), macOS: Schlüsselbund,
Linux: Secret Service. Die Datenbank enthält nur den Schlüsselnamen (``credential_ref``).
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Final

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from fmo.core.errors import ConfigurationError, ValidationError
from fmo.domain.models import Credentials

logger = logging.getLogger(__name__)

DEFAULT_SERVICE_NAME: Final = "FritzMeshOptimizer"


def _serialize(credentials: Credentials) -> str:
    return json.dumps({"v": 1, "username": credentials.username, "password": credentials.password})


def _deserialize(raw: str) -> Credentials | None:
    try:
        data = json.loads(raw)
        return Credentials(username=data.get("username"), password=str(data["password"]))
    except (ValueError, KeyError, TypeError, ValidationError):
        logger.warning("Gespeicherte Zugangsdaten sind beschädigt und werden ignoriert.")
        return None


class KeyringCredentialStore:
    """Implementiert ``CredentialStorePort`` über ``keyring``."""

    def __init__(self, service_name: str = DEFAULT_SERVICE_NAME) -> None:
        self._service = service_name

    def save(self, ref: str, credentials: Credentials) -> None:
        try:
            keyring.set_password(self._service, ref, _serialize(credentials))
        except KeyringError as exc:
            raise ConfigurationError(
                "Zugangsdaten konnten nicht im Credential Store des Systems gespeichert werden.",
                details={"reason": type(exc).__name__},
            ) from exc

    def load(self, ref: str) -> Credentials | None:
        try:
            raw = keyring.get_password(self._service, ref)
        except KeyringError as exc:
            raise ConfigurationError(
                "Der Credential Store des Systems ist nicht verfügbar.",
                details={"reason": type(exc).__name__},
            ) from exc
        return _deserialize(raw) if raw is not None else None

    def delete(self, ref: str) -> None:
        try:
            keyring.delete_password(self._service, ref)
        except PasswordDeleteError:
            return
        except KeyringError as exc:
            logger.warning("Zugangsdaten %s konnten nicht gelöscht werden: %r", ref, exc)


class InMemoryCredentialStore:
    """Flüchtiger Store für Tests und Umgebungen ohne System-Credential-Store."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._lock = threading.Lock()

    def save(self, ref: str, credentials: Credentials) -> None:
        with self._lock:
            self._data[ref] = _serialize(credentials)

    def load(self, ref: str) -> Credentials | None:
        with self._lock:
            raw = self._data.get(ref)
        return _deserialize(raw) if raw is not None else None

    def delete(self, ref: str) -> None:
        with self._lock:
            self._data.pop(ref, None)
