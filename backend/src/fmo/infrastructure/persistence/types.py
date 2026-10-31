"""Eigene SQLAlchemy-Spaltentypen."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import DateTime, Dialect
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """Speichert Zeitstempel als naive UTC-Werte und liefert sie zeitzonenbewusst (UTC) zurück.

    SQLite besitzt keinen Datentyp mit Zeitzone; ohne diese Normalisierung würden
    zeitzonenbewusste und naive Werte vermischt und Vergleiche/Sortierungen falsch.
    Naive Eingabewerte werden abgelehnt, damit lokale Zeiten nicht unbemerkt als UTC
    gespeichert werden.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            msg = "Naive datetime-Werte sind nicht erlaubt; bitte zeitzonenbewusst (UTC) übergeben."
            raise ValueError(msg)
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


def utcnow() -> datetime:
    """Aktueller Zeitpunkt in UTC (zeitzonenbewusst)."""
    return datetime.now(UTC)
