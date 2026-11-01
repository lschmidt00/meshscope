"""Domänenmodelle für Empfehlungen und Standortberatung."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from fmo.domain.models.health import HealthCategory
from fmo.domain.models.topology import PlacementHint, WifiBand


class Priority(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        return list(Priority).index(self)


class RecommendationStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    """Vom Nutzer als erledigt markiert."""
    DISMISSED = "dismissed"
    """Vom Nutzer verworfen – wird bei Neuberechnung nicht erneut geöffnet."""
    RESOLVED = "resolved"
    """Automatisch geschlossen: Ursache tritt nicht mehr auf."""


@dataclass(frozen=True, slots=True)
class Recommendation:
    rule_id: str
    """Stabiler Bezeichner der Regel, z. B. ``R01_repeater_move_closer``."""
    priority: Priority
    category: HealthCategory
    title: str
    description: str
    actions: tuple[str, ...]
    subject_key: str | None = None
    """Stabiler Bezug (MAC des Geräts oder ``None`` für netzweite Empfehlungen)."""
    subject_label: str | None = None
    expected_gain_points: float | None = None
    """Geschätzte Verbesserung des Health-Scores (Simulation); ``None`` = nicht quantifizierbar."""
    evidence: dict[str, str | int | float | None] = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        """Identität über Neuberechnungen hinweg (Regel + Bezug)."""
        return f"{self.rule_id}:{self.subject_key or '-'}"


class PlacementVerdict(StrEnum):
    KEEP = "keep"
    MOVE_CLOSER = "move_closer"
    MOVE_AWAY = "move_away"
    USE_WIRED = "use_wired"
    """Funk-Anbindung reicht auch mit besserem Standort kaum – Kabel/Powerline empfohlen."""
    WIRED = "wired"
    """Bereits per LAN/Powerline angebunden – Standort frei wählbar."""


@dataclass(frozen=True, slots=True)
class BandAssessment:
    band: WifiBand
    signal_dbm: int | None
    rate_ratio: float | None
    avm_hint: PlacementHint | None
    verdict: PlacementVerdict


@dataclass(frozen=True, slots=True)
class PlacementAdvice:
    node_uid: str
    node_label: str
    parent_uid: str | None
    parent_label: str | None
    verdict: PlacementVerdict
    bands: tuple[BandAssessment, ...]
    distance_factor: float | None
    """Geschätzter Faktor für die Entfernung zum übergeordneten Gerät (0,4 = auf 40 %)."""
    explanation: str
