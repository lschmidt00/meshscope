"""Schemas für Messwerte und automatische Messung."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from fmo.application.monitoring import MonitoringStatus, NetworkRunResult
from fmo.application.use_cases.monitoring import LabeledSeries, MetricCatalogItem
from fmo.domain.models import MeasurementSubject


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class SeriesPointRead(_Frozen):
    ts: datetime
    value: float


class SeriesRead(_Frozen):
    metric: str
    subject_type: MeasurementSubject
    subject_key: str
    label: str = Field(description="Anzeigename, z. B. „FRITZ!Repeater 2400 · 5 GHz“")
    unit: str
    points: list[SeriesPointRead]

    @classmethod
    def from_domain(cls, item: LabeledSeries) -> SeriesRead:
        series = item.series
        return cls(
            metric=series.metric,
            subject_type=series.subject_type,
            subject_key=series.subject_key,
            label=item.label,
            unit=series.unit,
            points=[SeriesPointRead(ts=p.ts, value=p.value) for p in series.points],
        )


class CatalogSubjectRead(_Frozen):
    subject_key: str
    label: str


class MetricCatalogRead(_Frozen):
    metric: str
    label: str
    unit: str
    subject_type: MeasurementSubject
    subjects: list[CatalogSubjectRead]

    @classmethod
    def from_domain(cls, item: MetricCatalogItem) -> MetricCatalogRead:
        return cls(
            metric=item.metric,
            label=item.label,
            unit=item.unit,
            subject_type=item.subject_type,
            subjects=[CatalogSubjectRead(subject_key=k, label=label) for k, label in item.subjects],
        )


class NetworkRunResultRead(_Frozen):
    network_id: int
    network_name: str
    finished_at: datetime
    ok: bool
    message: str
    health_total: float | None

    @classmethod
    def from_domain(cls, result: NetworkRunResult) -> NetworkRunResultRead:
        return cls(
            network_id=result.network_id,
            network_name=result.network_name,
            finished_at=result.finished_at,
            ok=result.ok,
            message=result.message,
            health_total=result.health_total,
        )


class MonitoringStatusRead(_Frozen):
    enabled: bool
    interval_minutes: int
    running: bool
    last_run_started_at: datetime | None
    last_run_finished_at: datetime | None
    next_run_at: datetime | None
    last_retention_at: datetime | None
    results: list[NetworkRunResultRead]

    @classmethod
    def from_domain(cls, status: MonitoringStatus) -> MonitoringStatusRead:
        return cls(
            enabled=status.enabled,
            interval_minutes=status.interval_minutes,
            running=status.running,
            last_run_started_at=status.last_run_started_at,
            last_run_finished_at=status.last_run_finished_at,
            next_run_at=status.next_run_at,
            last_retention_at=status.last_retention_at,
            results=[
                NetworkRunResultRead.from_domain(r)
                for r in sorted(status.results.values(), key=lambda r: r.network_id)
            ],
        )


class RetentionReportRead(_Frozen):
    aggregated_hours: int
    raw_deleted: int
    hourly_deleted: int
    snapshots_deleted: int
    scores_deleted: int
