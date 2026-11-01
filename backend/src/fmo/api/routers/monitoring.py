"""Endpunkte für Messwerte und die automatische Messung."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from fmo.api.container import ServicesDep
from fmo.api.schemas.monitoring import (
    MetricCatalogRead,
    MonitoringStatusRead,
    RetentionReportRead,
    SeriesRead,
)

router = APIRouter(tags=["monitoring"])


@router.get(
    "/networks/{network_id}/measurements",
    response_model=list[SeriesRead],
    summary="Zeitreihen einer Metrik (je Subjekt eine Serie)",
    description="Rohwerte der letzten Tage und ältere Stundenmittel gemeinsam. Standardzeitraum: "
    "letzte 24 Stunden. Verfügbare Metriken liefert `/measurements/catalog`.",
)
def get_measurements(
    network_id: int,
    services: ServicesDep,
    *,
    metric: Annotated[str, Query(min_length=3, max_length=64, examples=["link.signal_dbm"])],
    start: Annotated[datetime | None, Query(alias="from")] = None,
    end: Annotated[datetime | None, Query(alias="to")] = None,
    subject_key: Annotated[str | None, Query(max_length=64)] = None,
) -> list[SeriesRead]:
    series = services.measurements.series(
        network_id, metric, start=start, end=end, subject_key=subject_key
    )
    return [SeriesRead.from_domain(item) for item in series]


@router.get(
    "/networks/{network_id}/measurements/catalog",
    response_model=list[MetricCatalogRead],
    summary="Verfügbare Metriken und Subjekte mit Anzeigenamen",
)
def get_measurement_catalog(
    network_id: int,
    services: ServicesDep,
    days: Annotated[int, Query(ge=1, le=400)] = 30,
) -> list[MetricCatalogRead]:
    return [
        MetricCatalogRead.from_domain(item)
        for item in services.measurements.catalog(network_id, days=days)
    ]


@router.get(
    "/monitoring/status",
    response_model=MonitoringStatusRead,
    summary="Status der automatischen Messung",
)
def get_monitoring_status(services: ServicesDep) -> MonitoringStatusRead:
    return MonitoringStatusRead.from_domain(services.monitoring.status)


@router.post(
    "/monitoring/run",
    response_model=MonitoringStatusRead,
    summary="Messlauf für alle Netzwerke sofort ausführen",
    responses={409: {"description": "Es läuft bereits ein Messlauf"}},
)
async def run_monitoring(services: ServicesDep) -> MonitoringStatusRead:
    await services.monitoring.run_now()
    return MonitoringStatusRead.from_domain(services.monitoring.status)


@router.post(
    "/monitoring/retention",
    response_model=RetentionReportRead,
    summary="Aufbewahrungsregeln sofort anwenden (Verdichtung, Ausdünnung)",
)
async def apply_retention(services: ServicesDep) -> RetentionReportRead:
    report = await services.monitoring.apply_retention()
    return RetentionReportRead(
        aggregated_hours=report.aggregated_hours,
        raw_deleted=report.raw_deleted,
        hourly_deleted=report.hourly_deleted,
        snapshots_deleted=report.snapshots_deleted,
        scores_deleted=report.scores_deleted,
    )
