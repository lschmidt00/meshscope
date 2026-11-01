"""Automatische, periodische Messung aller eingerichteten Netzwerke.

Bewusst ein schlanker ``asyncio``-Dienst statt APScheduler (Abweichung von Planung A-7): Es gibt
nur zwei periodische Aufgaben ohne Kalenderlogik. Die eigentliche Arbeit (TR-064, Datenbank) ist
synchron und läuft in Worker-Threads, damit die API währenddessen erreichbar bleibt.

* Ein Messlauf misst alle Netzwerke mit hinterlegten Zugangsdaten nacheinander.
* Läufe überlappen nie (Sperre); ein manuell angestoßener Lauf während eines laufenden wird
  abgelehnt.
* Fehler eines Netzwerks (z. B. FRITZ!Box nicht erreichbar) werden protokolliert und im Status
  angezeigt, ohne andere Netzwerke oder den Dienst zu beeinträchtigen.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.repositories import StoredNetwork
from fmo.application.use_cases.monitoring import ApplyRetention, RetentionReport
from fmo.core.errors import AppError, ConflictError

logger = logging.getLogger(__name__)

NetworkLister = Callable[[], list[StoredNetwork]]
NetworkAnalyzer = Callable[[int], float | None]
"""Führt einen Messlauf für ein Netzwerk aus und liefert den Health-Score (oder ``None``)."""


@dataclass(frozen=True, slots=True)
class NetworkRunResult:
    network_id: int
    network_name: str
    finished_at: datetime
    ok: bool
    message: str
    health_total: float | None = None


@dataclass(slots=True)
class MonitoringStatus:
    enabled: bool
    interval_minutes: int
    running: bool = False
    last_run_started_at: datetime | None = None
    last_run_finished_at: datetime | None = None
    next_run_at: datetime | None = None
    last_retention_at: datetime | None = None
    results: dict[int, NetworkRunResult] = field(default_factory=dict)


class MonitoringService:
    def __init__(
        self,
        *,
        list_networks: NetworkLister,
        analyze: NetworkAnalyzer,
        retention: ApplyRetention,
        clock: ClockPort,
        enabled: bool,
        interval_minutes: int,
        initial_delay_s: float = 30.0,
        retention_interval_s: float = 6 * 3600,
    ) -> None:
        self._list_networks = list_networks
        self._analyze = analyze
        self._retention = retention
        self._clock = clock
        self._initial_delay_s = initial_delay_s
        self._retention_interval_s = retention_interval_s
        self._status = MonitoringStatus(enabled=enabled, interval_minutes=interval_minutes)
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._last_retention_monotonic: float | None = None

    @property
    def status(self) -> MonitoringStatus:
        return self._status

    async def start(self) -> None:
        if not self._status.enabled or self._task is not None:
            return
        self._status.next_run_at = self._clock.now() + timedelta(seconds=self._initial_delay_s)
        self._task = asyncio.get_running_loop().create_task(self._loop(), name="fmo-monitoring")
        logger.info(
            "Automatische Messung gestartet",
            extra={"interval_minutes": self._status.interval_minutes},
        )

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._status.next_run_at = None

    async def run_now(self) -> list[NetworkRunResult]:
        """Manuell angestoßener Messlauf (abgelehnt, wenn bereits einer läuft)."""
        if self._lock.locked():
            msg = "Es läuft bereits ein Messlauf. Bitte kurz warten."
            raise ConflictError(msg)
        return await self.run_once()

    async def run_once(self) -> list[NetworkRunResult]:
        async with self._lock:
            self._status.running = True
            self._status.last_run_started_at = self._clock.now()
            try:
                networks = await asyncio.to_thread(self._list_networks)
                results = [
                    await self._measure(network)
                    for network in networks
                    if network.credential_ref is not None
                ]
            finally:
                self._status.running = False
                self._status.last_run_finished_at = self._clock.now()
            for result in results:
                self._status.results[result.network_id] = result
            return results

    async def apply_retention(self) -> RetentionReport:
        report = await asyncio.to_thread(self._retention.execute)
        self._status.last_retention_at = self._clock.now()
        self._last_retention_monotonic = time.monotonic()
        return report

    async def _measure(self, network: StoredNetwork) -> NetworkRunResult:
        try:
            total = await asyncio.to_thread(self._analyze, network.id)
        except AppError as exc:
            logger.warning(
                "Messlauf für Netzwerk fehlgeschlagen",
                extra={"network_id": network.id, "error_code": exc.code},
            )
            return NetworkRunResult(network.id, network.name, self._clock.now(), False, exc.message)
        except Exception:
            logger.exception("Unerwarteter Fehler im Messlauf", extra={"network_id": network.id})
            return NetworkRunResult(
                network.id, network.name, self._clock.now(), False, AppError.default_message
            )
        return NetworkRunResult(
            network.id, network.name, self._clock.now(), True, "Messung erfolgreich", total
        )

    def _retention_due(self) -> bool:
        if self._last_retention_monotonic is None:
            return True
        return time.monotonic() - self._last_retention_monotonic >= self._retention_interval_s

    async def _loop(self) -> None:
        await asyncio.sleep(self._initial_delay_s)
        interval = self._status.interval_minutes * 60
        while True:
            started = time.monotonic()
            try:
                await self.run_once()
                if self._retention_due():
                    await self.apply_retention()
            except Exception:
                logger.exception("Fehler in der automatischen Messung")
            delay = max(1.0, interval - (time.monotonic() - started))
            self._status.next_run_at = self._clock.now() + timedelta(seconds=delay)
            await asyncio.sleep(delay)
