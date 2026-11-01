"""Ausführung aller Regeln und Sortierung der Empfehlungen."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fmo.domain.models import HealthHistory, HealthScore, Recommendation, Topology
from fmo.domain.placement.advisor import advise
from fmo.domain.recommendations.context import RecommendationContext
from fmo.domain.recommendations.rules.base import Rule
from fmo.domain.recommendations.rules.clients import (
    BandSteering,
    ClientsUnbalanced,
    CoverageGap,
    RadioCrowded,
    StickyClients,
)
from fmo.domain.recommendations.rules.maintenance import (
    FirmwareBehindMaster,
    LowAvailability,
    TopologyUnstable,
)
from fmo.domain.recommendations.rules.placement import (
    NodeUnreachable,
    RepeaterChain,
    RepeaterMoveAway,
    RepeaterMoveCloser,
    RepeaterUseWired,
)
from fmo.domain.recommendations.rules.radio import (
    ChannelBusy,
    DfsChannelNotice,
    HighNoise,
    WideChannel24,
)
from fmo.domain.scoring.scorer import HealthScorer

logger = logging.getLogger(__name__)

DEFAULT_RULES: tuple[Rule, ...] = (
    RepeaterMoveCloser(),
    RepeaterUseWired(),
    RepeaterMoveAway(),
    RepeaterChain(),
    NodeUnreachable(),
    ChannelBusy(),
    WideChannel24(),
    HighNoise(),
    DfsChannelNotice(),
    BandSteering(),
    StickyClients(),
    ClientsUnbalanced(),
    RadioCrowded(),
    CoverageGap(),
    FirmwareBehindMaster(),
    LowAvailability(),
    TopologyUnstable(),
)


class RecommendationEngine:
    def __init__(
        self, rules: Sequence[Rule] = DEFAULT_RULES, scorer: HealthScorer | None = None
    ) -> None:
        self._rules = tuple(rules)
        self._scorer = scorer or HealthScorer()

    def recommend(
        self,
        topology: Topology,
        health: HealthScore,
        history: HealthHistory | None = None,
    ) -> list[Recommendation]:
        ctx = RecommendationContext(
            topology=topology,
            health=health,
            placement=tuple(advise(topology)),
            history=history,
            scorer=self._scorer,
        )
        unique: dict[str, Recommendation] = {}
        for rule in self._rules:
            for recommendation in rule.evaluate(ctx):
                unique.setdefault(recommendation.fingerprint, recommendation)
        return sorted(
            unique.values(),
            key=lambda r: (r.priority.rank, -(r.expected_gain_points or 0.0), r.rule_id),
        )
