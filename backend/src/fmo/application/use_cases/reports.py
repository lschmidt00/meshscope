"""Use Cases für PDF-Berichte (Erzeugen, Auflisten, Herunterladen, Löschen)."""

from __future__ import annotations

import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.reporting import ReportFileStorePort, ReportRendererPort
from fmo.application.ports.repositories import (
    NewReport,
    StoredHealthScore,
    StoredReport,
    StoredSnapshot,
    UnitOfWorkPort,
)
from fmo.application.use_cases.health import ComputeHealthScore, history_from_summaries
from fmo.application.use_cases.networks import UnitOfWorkFactory, require_network
from fmo.core.errors import NotFoundError, ValidationError
from fmo.domain.monitoring.metrics import NETWORK_SUBJECT
from fmo.domain.placement.advisor import advise
from fmo.domain.reporting import ReportInput, TrendPoint, build_report

logger = logging.getLogger(__name__)

MIN_PERIOD_DAYS = 1
MAX_PERIOD_DAYS = 365
TREND_METRIC = "network.health_score"
FALLBACK_SCORE_LIMIT = 2000


@dataclass(frozen=True, slots=True)
class ReportFile:
    report: StoredReport
    content: bytes
    media_type: str
    download_name: str


class GenerateReport:
    """Erzeugt einen Bericht aus dem neuesten Health-Score und dem Verlauf des Zeitraums.

    Liegt noch kein Health-Score vor, wird er aus dem neuesten Topologie-Snapshot berechnet.
    Die Erzeugung dauert typischerweise deutlich unter einer Sekunde und läuft daher synchron
    (Abweichung von der Planung, die einen Hintergrund-Job vorsah).
    """

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: ClockPort,
        compute_health: ComputeHealthScore,
        renderer: ReportRendererPort,
        files: ReportFileStorePort,
        app_version: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._compute_health = compute_health
        self._renderer = renderer
        self._files = files
        self._app_version = app_version

    def execute(
        self, network_id: int, *, period_days: int = 30, anonymize: bool = False
    ) -> StoredReport:
        if not MIN_PERIOD_DAYS <= period_days <= MAX_PERIOD_DAYS:
            msg = (
                f"Der Zeitraum muss zwischen {MIN_PERIOD_DAYS} und {MAX_PERIOD_DAYS} Tagen liegen."
            )
            raise ValidationError(msg, details={"period_days": period_days})
        now = self._clock.now()
        start = now - timedelta(days=period_days)

        health = self._latest_health(network_id)
        with self._uow_factory() as uow:
            network = require_network(uow, network_id)
            snapshot = _snapshot_for(uow, network_id, health)
            summaries = uow.topology.summaries_between(network_id, start, now)
            trend = _trend(uow, network_id, start, now)
            recommendations = [
                (stored.recommendation, stored.status)
                for stored in uow.recommendations.list(network_id)
            ]
        history = history_from_summaries(summaries, window_hours=period_days * 24)
        data = build_report(
            ReportInput(
                network_name=network.name,
                topology=snapshot.topology,
                score=health.score,
                computed_at=health.computed_at,
                generated_at=now,
                period_start=start,
                period_end=now,
                app_version=self._app_version,
                recommendations=recommendations,
                placement=advise(snapshot.topology),
                trend=trend,
                snapshot_count=history.snapshot_count,
                structure_changes=history.structure_changes,
            ),
            anonymize=anonymize,
        )
        content = self._renderer.render(data)
        file_name = (
            f"bericht-{network_id}-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
            f".{self._renderer.file_extension}"
        )
        self._files.write(file_name, content)
        try:
            with self._uow_factory() as uow:
                stored = uow.reports.add(
                    NewReport(
                        network_id=network_id,
                        health_score_id=health.id,
                        created_at=now,
                        period_start=start,
                        period_end=now,
                        title=f"Netzwerkbericht {data.meta.network_name}",
                        file_name=file_name,
                        file_sha256=hashlib.sha256(content).hexdigest(),
                        size_bytes=len(content),
                        anonymized=anonymize,
                    )
                )
        except Exception:
            self._files.delete(file_name)
            raise
        logger.info(
            "Bericht erzeugt",
            extra={
                "network_id": network_id,
                "report_id": stored.id,
                "size_bytes": stored.size_bytes,
                "anonymized": anonymize,
            },
        )
        return stored

    def _latest_health(self, network_id: int) -> StoredHealthScore:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            stored = uow.health.latest(network_id)
        if stored is not None:
            return stored
        return self._compute_health.execute(network_id)


def _snapshot_for(
    uow: UnitOfWorkPort, network_id: int, health: StoredHealthScore
) -> StoredSnapshot:
    snapshot = (
        uow.topology.get(network_id, health.snapshot_id) if health.snapshot_id is not None else None
    ) or uow.topology.latest(network_id)
    if snapshot is None:
        raise NotFoundError(
            "Es liegt keine Topologie vor. Bitte zuerst die Topologie auslesen.",
            details={"network_id": network_id},
        )
    return snapshot


def _trend(
    uow: UnitOfWorkPort, network_id: int, start: datetime, end: datetime
) -> list[TrendPoint]:
    """Health-Score-Verlauf aus den Messwerten; ohne Messwerte aus gespeicherten Scores."""
    series = uow.measurements.series(network_id, TREND_METRIC, start, end, NETWORK_SUBJECT)
    points = [TrendPoint(p.ts, p.value) for s in series for p in s.points]
    if points:
        return points
    scores = uow.health.list_recent(network_id, limit=FALLBACK_SCORE_LIMIT, offset=0)
    return [
        TrendPoint(s.computed_at, s.score.total) for s in scores if start <= s.computed_at <= end
    ]


class ReportQueries:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        files: ReportFileStorePort,
        media_type: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._files = files
        self._media_type = media_type

    def list(self, network_id: int) -> list[StoredReport]:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            return uow.reports.list(network_id)

    def get(self, network_id: int, report_id: int) -> StoredReport:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            report = uow.reports.get(network_id, report_id)
        if report is None:
            raise NotFoundError(
                f"Bericht {report_id} wurde nicht gefunden.",
                details={"network_id": network_id, "report_id": report_id},
            )
        return report

    def file(self, network_id: int, report_id: int) -> ReportFile:
        report = self.get(network_id, report_id)
        content = self._files.read(report.file_name)
        if hashlib.sha256(content).hexdigest() != report.file_sha256:
            logger.warning(
                "Berichtsdatei wurde verändert",
                extra={"report_id": report_id, "file_name": report.file_name},
            )
        return ReportFile(
            report=report,
            content=content,
            media_type=self._media_type,
            download_name=download_name(report),
        )

    def delete(self, network_id: int, report_id: int) -> None:
        report = self.get(network_id, report_id)
        with self._uow_factory() as uow:
            uow.reports.delete(report.id)
        self._files.delete(report.file_name)


def download_name(report: StoredReport) -> str:
    """Sprechender Dateiname für den Download, z. B. ``Mesh-Bericht_2026-11-01.pdf``."""
    suffix = "_anonym" if report.anonymized else ""
    extension = report.file_name.rsplit(".", 1)[-1]
    return f"Mesh-Bericht_{report.created_at:%Y-%m-%d_%H%M}{suffix}.{extension}"
