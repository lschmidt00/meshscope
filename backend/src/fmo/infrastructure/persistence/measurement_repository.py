"""SQLAlchemy-Implementierung des ``MeasurementRepositoryPort``."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from fmo.application.ports.repositories import CatalogEntry, Series, SeriesPoint
from fmo.domain.models import MeasurementResolution, MeasurementSubject
from fmo.domain.monitoring.metrics import MeasurementPoint
from fmo.domain.monitoring.retention import HourlyAggregate, RawSample
from fmo.infrastructure.persistence.orm import Measurement
from fmo.infrastructure.persistence.types import UTCDateTime

_BATCH = 500


class SqlMeasurementRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_many(self, network_id: int, points: Sequence[MeasurementPoint]) -> int:
        # ORM-Objekte statt Bulk-Insert: die Validierung der Modelle (Metrikname, endliche Werte,
        # UTC-Zeitstempel) greift so auch hier.
        self._session.add_all(
            Measurement(
                network_id=network_id,
                subject_type=point.subject_type,
                subject_key=point.subject_key,
                metric=point.metric,
                value=point.value,
                unit=point.unit,
                ts=point.ts,
                resolution=MeasurementResolution.RAW,
            )
            for point in points
        )
        self._session.flush()
        return len(points)

    def series(
        self,
        network_id: int,
        metric: str,
        start: datetime,
        end: datetime,
        subject_key: str | None = None,
    ) -> list[Series]:
        query = (
            select(Measurement)
            .where(
                Measurement.network_id == network_id,
                Measurement.metric == metric,
                Measurement.ts >= start,
                Measurement.ts <= end,
            )
            .order_by(Measurement.subject_key, Measurement.ts)
        )
        if subject_key is not None:
            query = query.where(Measurement.subject_key == subject_key)
        grouped: dict[str, list[Measurement]] = defaultdict(list)
        for row in self._session.scalars(query):
            grouped[row.subject_key].append(row)
        return [
            Series(
                metric=metric,
                subject_type=rows[0].subject_type,
                subject_key=key,
                unit=rows[0].unit,
                points=[SeriesPoint(ts=row.ts, value=row.value) for row in rows],
            )
            for key, rows in sorted(grouped.items())
        ]

    def catalog(self, network_id: int, since: datetime) -> list[CatalogEntry]:
        rows = self._session.execute(
            select(
                Measurement.metric,
                Measurement.subject_type,
                Measurement.subject_key,
                func.max(Measurement.unit),
                func.count(),
                func.max(Measurement.ts, type_=UTCDateTime()),
            )
            .where(Measurement.network_id == network_id, Measurement.ts >= since)
            .group_by(Measurement.metric, Measurement.subject_type, Measurement.subject_key)
            .order_by(Measurement.metric, Measurement.subject_key)
        )
        return [
            CatalogEntry(
                metric=metric,
                subject_type=MeasurementSubject(subject_type),
                subject_key=key,
                unit=unit or "",
                count=int(count),
                last_ts=last,
            )
            for metric, subject_type, key, unit, count, last in rows
        ]

    def raw_before(self, cutoff: datetime, limit: int) -> list[tuple[int, int, RawSample]]:
        rows = self._session.scalars(
            select(Measurement)
            .where(
                Measurement.resolution == MeasurementResolution.RAW,
                Measurement.ts < cutoff,
            )
            .order_by(Measurement.ts, Measurement.id)
            .limit(limit)
        )
        return [
            (
                row.id,
                row.network_id,
                RawSample(
                    row.subject_type, row.subject_key, row.metric, row.unit, row.value, row.ts
                ),
            )
            for row in rows
        ]

    def add_hourly(self, network_id: int, aggregates: Sequence[HourlyAggregate]) -> int:
        if not aggregates:
            return 0
        self._session.execute(
            insert(Measurement),
            [
                {
                    "network_id": network_id,
                    "subject_type": aggregate.subject_type,
                    "subject_key": aggregate.subject_key,
                    "metric": aggregate.metric,
                    "value": aggregate.mean,
                    "unit": aggregate.unit,
                    "ts": aggregate.hour,
                    "resolution": MeasurementResolution.HOURLY,
                }
                for aggregate in aggregates
            ],
        )
        return len(aggregates)

    def delete_ids(self, ids: Sequence[int]) -> int:
        total = 0
        for start in range(0, len(ids), _BATCH):
            chunk = list(ids[start : start + _BATCH])
            result = self._session.execute(delete(Measurement).where(Measurement.id.in_(chunk)))
            total += result.rowcount or 0  # type: ignore[attr-defined]
        return total

    def delete_hourly_before(self, cutoff: datetime) -> int:
        result = self._session.execute(
            delete(Measurement).where(
                Measurement.resolution == MeasurementResolution.HOURLY, Measurement.ts < cutoff
            )
        )
        return result.rowcount or 0  # type: ignore[attr-defined]
