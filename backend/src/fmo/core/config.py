"""Typisierte Anwendungskonfiguration.

Quellen in absteigender Priorität:

1. Explizit übergebene Argumente (z. B. aus der CLI)
2. Umgebungsvariablen mit Präfix ``FMO_`` (z. B. ``FMO_LOG_LEVEL=DEBUG``)
3. ``.env``-Datei im Arbeitsverzeichnis (nur für die Entwicklung gedacht)
4. Die hier definierten Standardwerte

Alle Laufzeitdaten (Datenbank, Logs, Berichte) liegen in einem benutzereigenen
Datenverzeichnis, unter Windows ``%LOCALAPPDATA%\\FritzMeshOptimizer``.
"""

from __future__ import annotations

import os
import sys
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

APP_DIR_NAME_WINDOWS = "FritzMeshOptimizer"
APP_DIR_NAME_POSIX = "fritz-mesh-optimizer"

LogLevel = Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"]


class Environment(StrEnum):
    """Betriebsumgebung. Beeinflusst Standardwerte, z. B. das Log-Format."""

    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TEST = "test"


def default_data_dir() -> Path:
    """Liefert das plattformübliche, benutzereigene Datenverzeichnis.

    * Windows: ``%LOCALAPPDATA%\\FritzMeshOptimizer``
    * macOS:   ``~/Library/Application Support/fritz-mesh-optimizer``
    * Linux:   ``$XDG_DATA_HOME/fritz-mesh-optimizer`` bzw. ``~/.local/share/...``
    """
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / APP_DIR_NAME_WINDOWS
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME_POSIX
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return root / APP_DIR_NAME_POSIX


class Settings(BaseSettings):
    """Zentrale Konfiguration des Backends."""

    model_config = SettingsConfigDict(
        env_prefix="FMO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    app_name: str = "FRITZ! Mesh Optimizer"
    environment: Environment = Environment.PRODUCTION

    # --- Server -----------------------------------------------------------
    host: str = Field(
        default="127.0.0.1",
        description="Bind-Adresse. Aus Sicherheitsgründen standardmäßig nur Loopback.",
    )
    port: int = Field(
        default=0,
        ge=0,
        le=65535,
        description="TCP-Port; 0 = vom Betriebssystem frei gewählt (Tauri-Sidecar-Modus).",
    )

    # --- Sicherheit -------------------------------------------------------
    api_token: SecretStr | None = Field(
        default=None,
        description="Bearer-Token für alle geschützten Endpunkte. Fehlt er, wird beim Start "
        "ein zufälliger Token erzeugt und einmalig im Start-Handshake ausgegeben.",
    )
    allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default=["127.0.0.1", "localhost", "tauri.localhost"],
        description="Erlaubte Host-Header (Schutz gegen DNS-Rebinding).",
    )
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default=["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"],
        description="Erlaubte CORS-Origins (Tauri-WebView, optional Vite-Dev-Server).",
    )

    # --- Pfade ------------------------------------------------------------
    data_dir: Path = Field(default_factory=default_data_dir)
    database_url: str | None = Field(
        default=None,
        description="SQLAlchemy-URL. Standard: SQLite-Datei im Datenverzeichnis.",
    )

    # --- Logging ----------------------------------------------------------
    log_level: LogLevel = "INFO"
    log_json_console: bool | None = Field(
        default=None,
        description="Konsolen-Logs als JSON. Standard: nur in Produktion.",
    )
    log_file_enabled: bool = True
    log_file_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    log_file_backup_count: int = Field(default=5, ge=0)

    # --- Geräteerkennung & TR-064 -----------------------------------------
    discovery_ssdp_timeout_s: float = Field(default=3.0, gt=0, le=30)
    discovery_description_timeout_s: float = Field(default=3.0, gt=0, le=30)
    discovery_probe_timeout_s: float = Field(default=0.6, gt=0, le=10)
    discovery_max_probe_hosts: int = Field(
        default=1024, ge=0, le=65534, description="Maximale Subnetzgröße für den Port-Scan."
    )
    tr064_timeout_s: float = Field(default=10.0, gt=0, le=120)
    tr064_use_tls: bool = Field(
        default=False,
        description="TR-064 über HTTPS (Port 49443). Standard aus, da fritzconnection das "
        "Zertifikat nicht prüft; die Anmeldung ist per HTTP-Digest auch ohne TLS geschützt.",
    )
    credential_store: Literal["system", "memory"] = Field(
        default="system",
        description="'system' = Credential Store des Betriebssystems; 'memory' nur für Tests.",
    )
    credential_service_name: str = "FritzMeshOptimizer"

    # --- Automatische Messung & Aufbewahrung --------------------------------
    monitoring_enabled: bool = Field(
        default=True, description="Netzwerke periodisch messen (Verlauf, Stabilität)."
    )
    monitoring_interval_minutes: int = Field(default=15, ge=1, le=1440)
    monitoring_initial_delay_s: float = Field(
        default=30.0, ge=0, description="Wartezeit nach dem Start bis zur ersten Messung."
    )
    retention_raw_days: int = Field(default=7, ge=1, le=90)
    retention_hourly_days: int = Field(default=365, ge=2, le=3650)
    retention_snapshot_full_days: int = Field(default=2, ge=1, le=90)

    # --- Datenbank --------------------------------------------------------
    db_echo: bool = False
    db_busy_timeout_ms: int = Field(default=5000, ge=0)
    db_run_migrations_on_startup: bool = True

    @field_validator("allowed_hosts", "cors_origins", mode="before")
    @classmethod
    def _split_comma_separated(cls, value: object) -> object:
        """Erlaubt kommaseparierte Listen in Umgebungsvariablen."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _validate_token_strength(self) -> Settings:
        token = self.api_token
        if token is not None and len(token.get_secret_value()) < 32:  # noqa: PLR2004
            msg = "FMO_API_TOKEN muss mindestens 32 Zeichen lang sein."
            raise ValueError(msg)
        return self

    # --- Abgeleitete Werte ------------------------------------------------
    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def database_path(self) -> Path:
        return self.data_dir / "data" / "fmo.sqlite3"

    @property
    def effective_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.database_path.as_posix()}"

    @property
    def console_logs_as_json(self) -> bool:
        if self.log_json_console is not None:
            return self.log_json_console
        return self.environment is Environment.PRODUCTION

    def ensure_directories(self) -> None:
        """Legt alle benötigten Verzeichnisse an (idempotent)."""
        for directory in (self.data_dir, self.log_dir, self.reports_dir):
            directory.mkdir(parents=True, exist_ok=True)
        if self.database_url is None:
            self.database_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Prozessweit gecachte Settings aus Umgebung und ``.env``."""
    return Settings()
