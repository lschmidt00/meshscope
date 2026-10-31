"""Anwendungsweite Fehlerhierarchie.

Jeder Fehler trägt einen stabilen, maschinenlesbaren ``code``. Die API-Schicht übersetzt
die Fehlerklassen in HTTP-Statuscodes und RFC-9457-Problem-Details; tiefere Schichten
kennen kein HTTP.
"""

from __future__ import annotations

from typing import Any, ClassVar


class AppError(Exception):
    """Basisklasse aller erwarteten Fehler der Anwendung."""

    code: ClassVar[str] = "internal_error"
    default_message: ClassVar[str] = "Ein interner Fehler ist aufgetreten."

    def __init__(
        self, message: str | None = None, *, details: dict[str, Any] | None = None
    ) -> None:
        self.message = message or self.default_message
        self.details: dict[str, Any] = details or {}
        super().__init__(self.message)


class ConfigurationError(AppError):
    code = "configuration_error"
    default_message = "Die Konfiguration ist ungültig."


class ValidationError(AppError, ValueError):
    """Ungültige Eingabe. Erbt zusätzlich von ``ValueError`` für Kompatibilität mit Bibliotheken."""

    code = "validation_error"
    default_message = "Die Eingabe ist ungültig."


class AuthenticationError(AppError):
    """Fehlende oder ungültige Anmeldung an der lokalen API."""

    code = "unauthorized"
    default_message = "Authentifizierung erforderlich."


class NotFoundError(AppError):
    code = "not_found"
    default_message = "Die angeforderte Ressource wurde nicht gefunden."


class ConflictError(AppError):
    code = "conflict"
    default_message = "Die Ressource existiert bereits oder steht im Konflikt."


class PersistenceError(AppError):
    code = "persistence_error"
    default_message = "Der Zugriff auf die Datenbank ist fehlgeschlagen."


class DeviceUnreachableError(AppError):
    code = "device_unreachable"
    default_message = "Das Gerät ist nicht erreichbar."


class DeviceAuthenticationError(AppError):
    code = "device_authentication_failed"
    default_message = "Die Anmeldung am Gerät ist fehlgeschlagen."
