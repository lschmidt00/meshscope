"""Gemeinsame Schnittstelle der Regeln."""

from __future__ import annotations

from typing import ClassVar, Protocol

from fmo.domain.models import HealthCategory, Recommendation
from fmo.domain.recommendations.context import RecommendationContext


class Rule(Protocol):
    rule_id: ClassVar[str]
    category: ClassVar[HealthCategory]

    def evaluate(self, ctx: RecommendationContext) -> list[Recommendation]: ...
