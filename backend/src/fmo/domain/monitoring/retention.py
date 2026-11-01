"""Aufbewahrungsregeln: Verdichtung von Messwerten und Ausdünnung von Snapshots/Scores.

* Rohwerte älter als ``raw_days`` → Stundenmittel (``resolution = hourly``), Rohwerte gelöscht.
* Stundenwerte älter als ``hourly_days`` → gelöscht.
* Snapshots älter als ``snapshot_full_days`` bleiben nur erhalten, wenn sie der erste des Tages
  sind oder sich die Struktur gegenüber dem vorherigen Snapshot geändert hat.
* Health-Scores älter als ``raw_days`` → der letzte pro Stunde bleibt; älter als
  ``hourly_days`` → gelöscht.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from fmo.domain.models import MeasurementSubject


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    raw_days: int = 7
    hourly_days: int = 365
    snapshot_full_days: int = 2

    def __post_init__(self) -> None:
        if not 1 <= self.raw_days < self.hourly_days or self.snapshot_full_days < 1:
            msg = "Ungültige Aufbewahrung: 1 ≤ raw_days < hourly_days, snapshot_full_days ≥ 1."
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class RawSample:
    subject_type: MeasurementSubject
    subject_key: str
    metric: str
    unit: str
    value: float
    ts: datetime


@dataclass(frozen=True, slots=True)
class HourlyAggregate:
    subject_type: MeasurementSubject
    subject_key: str
    metric: str
    unit: str
    hour: datetime
    mean: float
    count: int


def aggregate_hourly(samples: Iterable[RawSample]) -> list[HourlyAggregate]:
    """Mittelwert je Subjekt, Metrik und voller Stunde (UTC)."""
    buckets: dict[tuple[MeasurementSubject, str, str, datetime], list[RawSample]] = defaultdict(
        list
    )
    for sample in samples:
        hour = sample.ts.replace(minute=0, second=0, microsecond=0)
        buckets[(sample.subject_type, sample.subject_key, sample.metric, hour)].append(sample)
    return [
        HourlyAggregate(
            subject_type=subject_type,
            subject_key=key,
            metric=metric,
            unit=items[0].unit,
            hour=hour,
            mean=round(sum(s.value for s in items) / len(items), 3),
            count=len(items),
        )
        for (subject_type, key, metric, hour), items in sorted(
            buckets.items(), key=lambda kv: kv[0][3]
        )
    ]


@dataclass(frozen=True, slots=True)
class SnapshotRef:
    id: int
    captured_at: datetime
    structure_hash: str


def snapshots_to_delete(snapshots: Sequence[SnapshotRef], cutoff: datetime) -> list[int]:
    """Snapshots vor ``cutoff``, die weder Tagesanfang noch Strukturwechsel sind."""
    ordered = sorted(snapshots, key=lambda s: (s.captured_at, s.id))
    doomed: list[int] = []
    previous_hash: str | None = None
    seen_days: set[str] = set()
    for snapshot in ordered:
        day = snapshot.captured_at.date().isoformat()
        keep = (
            snapshot.captured_at >= cutoff
            or day not in seen_days
            or snapshot.structure_hash != previous_hash
        )
        seen_days.add(day)
        previous_hash = snapshot.structure_hash
        if not keep:
            doomed.append(snapshot.id)
    return doomed


@dataclass(frozen=True, slots=True)
class ScoreRef:
    id: int
    computed_at: datetime


def scores_to_delete(
    scores: Sequence[ScoreRef], thin_before: datetime, drop_before: datetime
) -> list[int]:
    """Vor ``drop_before`` alles; zwischen ``drop_before`` und ``thin_before`` alle außer dem
    letzten Score jeder Stunde."""
    doomed: list[int] = []
    latest_per_hour: dict[datetime, ScoreRef] = {}
    for score in scores:
        if score.computed_at < drop_before:
            doomed.append(score.id)
        elif score.computed_at < thin_before:
            hour = score.computed_at.replace(minute=0, second=0, microsecond=0)
            current = latest_per_hour.get(hour)
            if current is None or (score.computed_at, score.id) > (current.computed_at, current.id):
                if current is not None:
                    doomed.append(current.id)
                latest_per_hour[hour] = score
            else:
                doomed.append(score.id)
    return sorted(doomed)
