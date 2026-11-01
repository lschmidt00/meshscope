"""Domänenmodelle des Health-Scores (Formeln: docs/05-health-score.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Final

ALGORITHM_VERSION: Final = "1.0.0"


class HealthCategory(StrEnum):
    SIGNAL = "signal"
    STABILITY = "stability"
    CHANNEL = "channel"
    INTERFERENCE = "interference"
    LOAD = "load"
    ROAMING = "roaming"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Grade(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    F = "F"

    @classmethod
    def from_score(cls, score: float) -> Grade:
        for threshold, grade in ((90, cls.A), (75, cls.B), (60, cls.C), (40, cls.D)):
            if score >= threshold:
                return grade
        return cls.F


@dataclass(frozen=True, slots=True)
class Finding:
    """Einzelne Beobachtung mit Auswirkung auf den Score."""

    severity: Severity
    code: str
    """Stabiler Bezeichner, z. B. ``backhaul_weak_signal`` (Grundlage für Empfehlungen)."""
    message: str
    subject_uid: str | None = None
    impact_points: float = 0.0
    """Abzug innerhalb der Teilbewertung (0–100-Skala), sofern quantifizierbar."""


@dataclass(frozen=True, slots=True)
class ScoreComponent:
    category: HealthCategory
    score: float | None
    """0–100; ``None`` = keine Daten (Kategorie wird aus der Gewichtung genommen)."""
    weight: float
    explanation: str
    findings: tuple[Finding, ...] = ()
    metrics: dict[str, float | int | None] = field(default_factory=dict)
    coverage: float = 1.0
    """Anteil der für diese Kategorie verfügbaren Daten (0–1)."""


@dataclass(frozen=True, slots=True)
class ScoringWeights:
    """Gewichte der Teilbewertungen (Summe = 1). Versioniert für Nachvollziehbarkeit."""

    signal: float = 0.25
    stability: float = 0.20
    channel: float = 0.15
    interference: float = 0.15
    load: float = 0.15
    roaming: float = 0.10
    name: str = "v1"

    def __post_init__(self) -> None:
        total = sum(self.as_mapping().values())
        if abs(total - 1.0) > 1e-6 or any(w < 0 for w in self.as_mapping().values()):  # noqa: PLR2004
            msg = f"Gewichte müssen nichtnegativ sein und sich zu 1 addieren (Summe {total:.3f})."
            raise ValueError(msg)

    def as_mapping(self) -> MappingProxyType[HealthCategory, float]:
        return MappingProxyType(
            {
                HealthCategory.SIGNAL: self.signal,
                HealthCategory.STABILITY: self.stability,
                HealthCategory.CHANNEL: self.channel,
                HealthCategory.INTERFERENCE: self.interference,
                HealthCategory.LOAD: self.load,
                HealthCategory.ROAMING: self.roaming,
            }
        )

    def of(self, category: HealthCategory) -> float:
        return self.as_mapping()[category]


@dataclass(frozen=True, slots=True)
class HealthHistory:
    """Verlaufsdaten für die Stabilitätsbewertung."""

    snapshot_count: int
    """Anzahl der Snapshots im Betrachtungszeitraum (inkl. aktuellem)."""
    structure_changes: int
    """Anzahl der Strukturwechsel zwischen aufeinanderfolgenden Snapshots im Zeitraum."""
    window_hours: int = 24


@dataclass(frozen=True, slots=True)
class HealthScore:
    total: float
    grade: Grade
    components: tuple[ScoreComponent, ...]
    weights: ScoringWeights
    coverage: float
    algorithm_version: str = ALGORITHM_VERSION

    def component(self, category: HealthCategory) -> ScoreComponent:
        return next(c for c in self.components if c.category is category)

    @property
    def findings(self) -> tuple[Finding, ...]:
        order = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}
        all_findings = [f for c in self.components for f in c.findings]
        return tuple(sorted(all_findings, key=lambda f: (order[f.severity], -f.impact_points)))
