"""Use Cases für Messwerte: Aufbewahrung und Abfragen mit lesbaren Bezeichnungen."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.repositories import CatalogEntry, Series, UnitOfWorkPort
from fmo.application.use_cases.networks import UnitOfWorkFactory, require_network
from fmo.core.errors import ValidationError
from fmo.domain.models import MeasurementSubject, Topology, WifiBand
from fmo.domain.monitoring.metrics import METRICS, NETWORK_SUBJECT
from fmo.domain.monitoring.retention import (
    RawSample,
    RetentionPolicy,
    aggregate_hourly,
    scores_to_delete,
    snapshots_to_delete,
)

logger = logging.getLogger(__name__)

RAW_BATCH = 20_000
MAX_RANGE_DAYS = 400


@dataclass(frozen=True, slots=True)
class RetentionReport:
    aggregated_hours: int = 0
    raw_deleted: int = 0
    hourly_deleted: int = 0
    snapshots_deleted: int = 0
    scores_deleted: int = 0


class ApplyRetention:
    """Verdichtet alte Messwerte und dünnt Snapshots und Scores aus (siehe ``RetentionPolicy``)."""

    def __init__(
        self, *, uow_factory: UnitOfWorkFactory, clock: ClockPort, policy: RetentionPolicy
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._policy = policy

    def execute(self) -> RetentionReport:
        now = self._clock.now()
        raw_cutoff = now - timedelta(days=self._policy.raw_days)
        hourly_cutoff = now - timedelta(days=self._policy.hourly_days)
        snapshot_cutoff = now - timedelta(days=self._policy.snapshot_full_days)

        aggregated, raw_deleted = self._compact(raw_cutoff)
        with self._uow_factory() as uow:
            hourly_deleted = uow.measurements.delete_hourly_before(hourly_cutoff)
            snapshots_deleted = scores_deleted = 0
            for network in uow.networks.list_all():
                refs = uow.topology.snapshot_refs(network.id, now)
                snapshots_deleted += uow.topology.delete_snapshots(
                    snapshots_to_delete(refs, snapshot_cutoff)
                )
                score_refs = uow.health.score_refs(network.id, raw_cutoff)
                scores_deleted += uow.health.delete_scores(
                    scores_to_delete(score_refs, raw_cutoff, hourly_cutoff)
                )
        report = RetentionReport(
            aggregated_hours=aggregated,
            raw_deleted=raw_deleted,
            hourly_deleted=hourly_deleted,
            snapshots_deleted=snapshots_deleted,
            scores_deleted=scores_deleted,
        )
        logger.info(
            "Aufbewahrung angewendet",
            extra={
                "aggregated_hours": aggregated,
                "raw_deleted": raw_deleted,
                "hourly_deleted": hourly_deleted,
                "snapshots_deleted": snapshots_deleted,
                "scores_deleted": scores_deleted,
            },
        )
        return report

    def _compact(self, cutoff: datetime) -> tuple[int, int]:
        """Verdichtet stapelweise; ein Stapel endet immer an einer vollen Stunde."""
        aggregated = deleted = 0
        while True:
            with self._uow_factory() as uow:
                rows = uow.measurements.raw_before(cutoff, RAW_BATCH)
                if not rows:
                    break
                if len(rows) == RAW_BATCH:
                    last_hour = rows[-1][2].ts.replace(minute=0, second=0, microsecond=0)
                    rows = [row for row in rows if row[2].ts < last_hour]
                    if (
                        not rows
                    ):  # eine einzelne Stunde größer als der Stapel – trotzdem verarbeiten
                        rows = uow.measurements.raw_before(cutoff, RAW_BATCH)
                per_network: dict[int, list[RawSample]] = defaultdict(list)
                for _, network_id, sample in rows:
                    per_network[network_id].append(sample)
                for network_id, samples in per_network.items():
                    aggregated += uow.measurements.add_hourly(network_id, aggregate_hourly(samples))
                deleted += uow.measurements.delete_ids([row_id for row_id, _, _ in rows])
        return aggregated, deleted


@dataclass(frozen=True, slots=True)
class LabeledSeries:
    series: Series
    label: str


@dataclass(frozen=True, slots=True)
class MetricCatalogItem:
    metric: str
    label: str
    unit: str
    subject_type: MeasurementSubject
    subjects: list[tuple[str, str]] = field(default_factory=list)
    """(subject_key, Bezeichnung)"""


class MeasurementQueries:
    def __init__(self, *, uow_factory: UnitOfWorkFactory, clock: ClockPort) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    def series(
        self,
        network_id: int,
        metric: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        subject_key: str | None = None,
    ) -> list[LabeledSeries]:
        if metric not in METRICS:
            raise ValidationError(f"Unbekannte Metrik: {metric}", details={"metric": metric})
        end = end or self._clock.now()
        start = start or end - timedelta(days=1)
        if start >= end or end - start > timedelta(days=MAX_RANGE_DAYS):
            msg = f"Zeitraum ungültig (Beginn vor Ende, höchstens {MAX_RANGE_DAYS} Tage)."
            raise ValidationError(msg)
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            found = uow.measurements.series(network_id, metric, start, end, subject_key)
            labels = self._labels(uow, network_id)
        return [LabeledSeries(series=s, label=subject_label(s.subject_key, labels)) for s in found]

    def catalog(self, network_id: int, *, days: int = 30) -> list[MetricCatalogItem]:
        since = self._clock.now() - timedelta(days=days)
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            entries = uow.measurements.catalog(network_id, since)
            labels = self._labels(uow, network_id)
        return build_catalog(entries, labels)

    @staticmethod
    def _labels(uow: UnitOfWorkPort, network_id: int) -> dict[str, str]:
        latest = uow.topology.latest(network_id)
        return node_labels(latest.topology) if latest is not None else {}


def node_labels(topology: Topology) -> dict[str, str]:
    """MAC → Anzeigename (Modell für AVM-Geräte, sonst Gerätename)."""
    labels: dict[str, str] = {}
    for node in topology.nodes:
        if node.mac is not None:
            labels[node.mac.value] = node.model or node.name or node.mac.value
    return labels


_BAND_LABELS = {band.value: band.label for band in WifiBand}
_MEDIUM_LABELS = {"lan": "LAN", "plc": "Powerline", "wlan": "WLAN", "unknown": "?"}


def subject_label(subject_key: str, labels: dict[str, str]) -> str:
    """Lesbarer Name eines Subjekts, z. B. „FRITZ!Repeater 2400 · 5 GHz“."""
    if subject_key == NETWORK_SUBJECT:
        return "Netzwerk"
    base, _, suffix = subject_key.partition("/")
    suffix_label = _BAND_LABELS.get(suffix) or _MEDIUM_LABELS.get(suffix, suffix)
    if ">" in base:
        _, _, target = base.partition(">")
        name = labels.get(target, target)
    else:
        name = labels.get(base, base)
    return f"{name} · {suffix_label}" if suffix else name


def build_catalog(entries: list[CatalogEntry], labels: dict[str, str]) -> list[MetricCatalogItem]:
    grouped: dict[str, list[CatalogEntry]] = defaultdict(list)
    for entry in entries:
        if entry.metric in METRICS:
            grouped[entry.metric].append(entry)
    items: list[MetricCatalogItem] = []
    for metric, info in METRICS.items():
        if metric not in grouped:
            continue
        subjects = sorted(
            ((e.subject_key, subject_label(e.subject_key, labels)) for e in grouped[metric]),
            key=lambda pair: pair[1],
        )
        items.append(
            MetricCatalogItem(
                metric=metric,
                label=info.label,
                unit=info.unit,
                subject_type=info.subject_type,
                subjects=subjects,
            )
        )
    return items
