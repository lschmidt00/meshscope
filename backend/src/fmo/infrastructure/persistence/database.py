"""Datenbankanbindung (SQLAlchemy 2.0, synchron).

Entscheidung: synchrone Engine statt ``AsyncEngine``. SQLite hat ohnehin genau einen
Schreiber, die Datenmengen eines Heimnetzes sind klein, und FastAPI führt synchrone
Endpunkte im Threadpool aus. Das vermeidet die zusätzliche Abhängigkeit ``aiosqlite``
und hält Repositories einfach testbar.

SQLite-Einstellungen pro Verbindung:

* ``journal_mode=WAL`` – Lesezugriffe der API blockieren nicht den Schreiber (Scheduler).
* ``foreign_keys=ON`` – SQLite erzwingt Fremdschlüssel sonst nicht.
* ``busy_timeout`` – kurzes Warten statt sofortigem ``database is locked``.
* ``synchronous=NORMAL`` – im WAL-Modus sicher und deutlich schneller als ``FULL``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fmo.core.errors import PersistenceError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DatabaseStatus:
    """Ergebnis einer Verbindungsprüfung."""

    ok: bool
    latency_ms: float
    detail: str | None = None


class Database:
    """Kapselt Engine und Session-Fabrik."""

    def __init__(self, url: str, *, echo: bool = False, busy_timeout_ms: int = 5000) -> None:
        self._url = url
        self._is_sqlite = url.startswith("sqlite")
        self._is_memory = self._is_sqlite and (
            ":memory:" in url or url in {"sqlite://", "sqlite:///"}
        )
        self._engine = self._create_engine(url, echo=echo, busy_timeout_ms=busy_timeout_ms)
        self._session_factory = sessionmaker(
            bind=self._engine, autoflush=False, expire_on_commit=False
        )

    def _create_engine(self, url: str, *, echo: bool, busy_timeout_ms: int) -> Engine:
        kwargs: dict[str, Any] = {"echo": echo, "future": True}
        if self._is_sqlite:
            # Verbindungen dürfen threadübergreifend genutzt werden (FastAPI-Threadpool);
            # die Session selbst bleibt pro Anfrage/Thread.
            kwargs["connect_args"] = {"check_same_thread": False}
            if self._is_memory:
                # Eine In-Memory-DB existiert nur innerhalb einer Verbindung.
                kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **kwargs)
        if self._is_sqlite:
            self._install_sqlite_pragmas(engine, busy_timeout_ms=busy_timeout_ms)
        return engine

    def _install_sqlite_pragmas(self, engine: Engine, *, busy_timeout_ms: int) -> None:
        use_wal = not self._is_memory

        @event.listens_for(engine, "connect")
        def _on_connect(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
                if use_wal:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
            finally:
                cursor.close()

    @property
    def engine(self) -> Engine:
        return self._engine

    @property
    def url(self) -> str:
        return self._url

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Transaktionale Session: Commit bei Erfolg, Rollback bei jedem Fehler."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except SQLAlchemyError as exc:
            session.rollback()
            logger.exception("Datenbanktransaktion fehlgeschlagen")
            raise PersistenceError(details={"reason": type(exc).__name__}) from exc
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def check(self) -> DatabaseStatus:
        """Führt eine minimale Abfrage aus und misst die Latenz."""
        started = time.perf_counter()
        try:
            with self._engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            latency = (time.perf_counter() - started) * 1000
            logger.warning("Datenbankprüfung fehlgeschlagen: %s", type(exc).__name__)
            return DatabaseStatus(ok=False, latency_ms=round(latency, 2), detail=type(exc).__name__)
        latency = (time.perf_counter() - started) * 1000
        return DatabaseStatus(ok=True, latency_ms=round(latency, 2))

    def dispose(self) -> None:
        """Schließt alle Verbindungen des Pools."""
        self._engine.dispose()
