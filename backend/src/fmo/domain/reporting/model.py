"""Darstellungsneutrales Modell eines Netzwerkberichts.

Enthält ausschließlich fertig aufbereitete, anzeigbare Werte (Texte bereits deutsch, ggf.
anonymisiert). Der Renderer (PDF, später evtl. HTML) trifft keine fachlichen Entscheidungen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fmo.domain.models import Grade, HealthCategory, PlacementVerdict, Priority, Severity


@dataclass(frozen=True, slots=True)
class ReportMeta:
    network_name: str
    generated_at: datetime
    period_start: datetime
    period_end: datetime
    anonymized: bool
    app_version: str
    algorithm_version: str
    weights_name: str

    @property
    def period_days(self) -> int:
        return max(1, round((self.period_end - self.period_start).total_seconds() / 86_400))


@dataclass(frozen=True, slots=True)
class ComponentLine:
    category: HealthCategory
    label: str
    score: float | None
    weight: float
    coverage: float
    explanation: str


@dataclass(frozen=True, slots=True)
class HealthSection:
    total: float
    grade: Grade
    rating: str
    """Einordnung in Worten, z. B. „gut“."""
    coverage: float
    computed_at: datetime
    components: tuple[ComponentLine, ...]


@dataclass(frozen=True, slots=True)
class FindingLine:
    severity: Severity
    severity_label: str
    category_label: str
    message: str


@dataclass(frozen=True, slots=True)
class TrendPoint:
    ts: datetime
    value: float


@dataclass(frozen=True, slots=True)
class TrendSection:
    points: tuple[TrendPoint, ...]
    snapshot_count: int
    structure_changes: int

    @property
    def has_data(self) -> bool:
        return len(self.points) > 0

    @property
    def minimum(self) -> float | None:
        return min((p.value for p in self.points), default=None)

    @property
    def maximum(self) -> float | None:
        return max((p.value for p in self.points), default=None)

    @property
    def mean(self) -> float | None:
        if not self.points:
            return None
        return sum(p.value for p in self.points) / len(self.points)

    @property
    def change(self) -> float | None:
        """Differenz letzter minus erster Wert im Zeitraum."""
        if len(self.points) < 2:  # noqa: PLR2004
            return None
        return self.points[-1].value - self.points[0].value


@dataclass(frozen=True, slots=True)
class DeviceLine:
    label: str
    model: str
    role: str
    firmware: str
    ip_address: str
    mac: str
    parent_label: str
    connection: tuple[str, ...]
    """Je Uplink eine Zeile, z. B. „5 GHz · 866 Mbit/s · −62 dBm“; leer beim Master."""
    client_count: int


@dataclass(frozen=True, slots=True)
class ClientSummary:
    total: int
    online: int
    by_connection: tuple[tuple[str, int], ...]
    """(Anbindung, Anzahl), z. B. („5 GHz“, 12) – absteigend sortiert."""


@dataclass(frozen=True, slots=True)
class PlacementLine:
    device_label: str
    parent_label: str
    verdict: PlacementVerdict
    verdict_label: str
    distance_factor: float | None
    explanation: str


@dataclass(frozen=True, slots=True)
class RecommendationLine:
    priority: Priority
    priority_label: str
    category_label: str
    title: str
    description: str
    actions: tuple[str, ...]
    expected_gain_points: float | None


@dataclass(frozen=True, slots=True)
class ReportData:
    meta: ReportMeta
    health: HealthSection
    trend: TrendSection
    findings: tuple[FindingLine, ...]
    devices: tuple[DeviceLine, ...]
    clients: ClientSummary
    placement: tuple[PlacementLine, ...]
    recommendations: tuple[RecommendationLine, ...]
    """Offene Empfehlungen, wichtigste zuerst."""
    closed_counts: tuple[tuple[str, int], ...]
    """(Status, Anzahl) der nicht offenen Empfehlungen, z. B. („erledigt“, 2)."""
