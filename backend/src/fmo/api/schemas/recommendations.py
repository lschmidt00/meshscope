"""Schemas für Empfehlungen und Standortberatung."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from fmo.api.schemas.health_score import HealthScoreSummaryRead
from fmo.application.ports.repositories import StoredRecommendation
from fmo.application.use_cases.recommendations import RecommendationRun
from fmo.domain.models import (
    HealthCategory,
    PlacementAdvice,
    PlacementHint,
    PlacementVerdict,
    Priority,
    RecommendationStatus,
    WifiBand,
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class RecommendationRead(_Frozen):
    id: int
    status: RecommendationStatus
    rule_id: str
    priority: Priority
    category: HealthCategory
    title: str
    description: str
    actions: list[str]
    subject_key: str | None
    subject_label: str | None
    expected_gain_points: float | None = Field(
        description="Geschätzte Verbesserung des Health-Scores in Punkten (Simulation)"
    )
    evidence: dict[str, str | int | float | None]
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None

    @classmethod
    def from_stored(cls, stored: StoredRecommendation) -> RecommendationRead:
        r = stored.recommendation
        return cls(
            id=stored.id,
            status=stored.status,
            rule_id=r.rule_id,
            priority=r.priority,
            category=r.category,
            title=r.title,
            description=r.description,
            actions=list(r.actions),
            subject_key=r.subject_key,
            subject_label=r.subject_label,
            expected_gain_points=r.expected_gain_points,
            evidence=dict(r.evidence),
            created_at=stored.created_at,
            updated_at=stored.updated_at,
            resolved_at=stored.resolved_at,
        )


class RecommendationRunRead(_Frozen):
    health: HealthScoreSummaryRead
    recommendations: list[RecommendationRead]

    @classmethod
    def from_run(cls, run: RecommendationRun, *, open_only: bool) -> RecommendationRunRead:
        items = [
            r for r in run.recommendations if not open_only or r.status is RecommendationStatus.OPEN
        ]
        return cls(
            health=HealthScoreSummaryRead.from_stored(run.health),
            recommendations=[RecommendationRead.from_stored(r) for r in items],
        )


class RecommendationStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: RecommendationStatus = Field(description="open, done oder dismissed")


class BandAssessmentRead(_Frozen):
    band: WifiBand
    signal_dbm: int | None
    rate_ratio: float | None
    avm_hint: PlacementHint | None
    verdict: PlacementVerdict


class PlacementAdviceRead(_Frozen):
    node_uid: str
    node_label: str
    parent_uid: str | None
    parent_label: str | None
    verdict: PlacementVerdict
    distance_factor: float | None = Field(
        description="Geschätzter Entfernungsfaktor zum übergeordneten Gerät (0,4 = auf 40 %)"
    )
    explanation: str
    bands: list[BandAssessmentRead]

    @classmethod
    def from_domain(cls, advice: PlacementAdvice) -> PlacementAdviceRead:
        return cls(
            node_uid=advice.node_uid,
            node_label=advice.node_label,
            parent_uid=advice.parent_uid,
            parent_label=advice.parent_label,
            verdict=advice.verdict,
            distance_factor=advice.distance_factor,
            explanation=advice.explanation,
            bands=[
                BandAssessmentRead(
                    band=b.band,
                    signal_dbm=b.signal_dbm,
                    rate_ratio=b.rate_ratio,
                    avm_hint=b.avm_hint,
                    verdict=b.verdict,
                )
                for b in advice.bands
            ],
        )
