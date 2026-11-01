"""Schemas für PDF-Berichte."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from fmo.application.ports.repositories import StoredReport
from fmo.application.use_cases.reports import MAX_PERIOD_DAYS, MIN_PERIOD_DAYS, download_name


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_days: int = Field(
        default=30,
        ge=MIN_PERIOD_DAYS,
        le=MAX_PERIOD_DAYS,
        description="Berichtszeitraum in Tagen (bis heute) für Verlauf und Strukturwechsel",
    )
    anonymize: bool = Field(
        default=False,
        description="MAC-Adressen entfernen, IP-Adressen kürzen, Geräte- und Netzwerknamen "
        "ersetzen (zum Weitergeben, z. B. an einen Dienstleister)",
    )


class ReportRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    network_id: int
    health_score_id: int | None
    title: str
    created_at: datetime
    period_start: datetime
    period_end: datetime
    anonymized: bool
    size_bytes: int
    file_sha256: str = Field(description="SHA-256 der PDF-Datei (Integritätsprüfung)")
    download_name: str = Field(description="Vorgeschlagener Dateiname für den Download")

    @classmethod
    def from_stored(cls, stored: StoredReport) -> ReportRead:
        return cls(
            id=stored.id,
            network_id=stored.network_id,
            health_score_id=stored.health_score_id,
            title=stored.title,
            created_at=stored.created_at,
            period_start=stored.period_start,
            period_end=stored.period_end,
            anonymized=stored.anonymized,
            size_bytes=stored.size_bytes,
            file_sha256=stored.file_sha256,
            download_name=download_name(stored),
        )
