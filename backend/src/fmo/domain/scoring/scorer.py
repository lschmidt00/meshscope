"""Gesamtbewertung: gewichtete Summe der Teilbewertungen.

    Gesamt = Σ (Gewicht_i · Score_i) / Σ Gewicht_i   über alle Kategorien mit Daten

Kategorien ohne Daten (Score ``None``) werden aus der Gewichtung genommen und die übrigen
Gewichte renormiert. Die Datenabdeckung wird separat ausgewiesen, damit ein hoher Score bei
dünner Datenlage erkennbar bleibt.
"""

from __future__ import annotations

from collections.abc import Callable

from fmo.domain.models import (
    Grade,
    HealthCategory,
    HealthHistory,
    HealthScore,
    ScoreComponent,
    ScoringWeights,
    Topology,
)
from fmo.domain.scoring.components.channel import score_channel
from fmo.domain.scoring.components.interference import score_interference
from fmo.domain.scoring.components.load import score_load
from fmo.domain.scoring.components.roaming import score_roaming
from fmo.domain.scoring.components.signal import score_signal
from fmo.domain.scoring.components.stability import score_stability
from fmo.domain.scoring.context import ScoringContext
from fmo.domain.scoring.math import weighted

ComponentScorer = Callable[[ScoringContext, float], ScoreComponent]

SCORERS: dict[HealthCategory, ComponentScorer] = {
    HealthCategory.SIGNAL: score_signal,
    HealthCategory.STABILITY: score_stability,
    HealthCategory.CHANNEL: score_channel,
    HealthCategory.INTERFERENCE: score_interference,
    HealthCategory.LOAD: score_load,
    HealthCategory.ROAMING: score_roaming,
}


class HealthScorer:
    def __init__(self, weights: ScoringWeights | None = None) -> None:
        self._weights = weights or ScoringWeights()

    def score(self, topology: Topology, history: HealthHistory | None = None) -> HealthScore:
        ctx = ScoringContext(topology=topology, history=history)
        components = tuple(
            scorer(ctx, self._weights.of(category)) for category, scorer in SCORERS.items()
        )
        total = weighted((c.score, c.weight) for c in components) or 0.0
        coverage = weighted((c.coverage, c.weight) for c in components) or 0.0
        return HealthScore(
            total=round(total, 1),
            grade=Grade.from_score(total),
            components=components,
            weights=self._weights,
            coverage=round(coverage, 3),
        )
