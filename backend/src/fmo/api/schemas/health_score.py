"""Schemas des Health-Scores."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from fmo.application.ports.repositories import StoredHealthScore
from fmo.application.use_cases.health import HealthScorePage
from fmo.domain.models import Finding, Grade, HealthCategory, ScoreComponent, Severity


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class FindingRead(_Frozen):
    severity: Severity
    code: str
    message: str
    subject_uid: str | None
    impact_points: float

    @classmethod
    def from_domain(cls, finding: Finding) -> FindingRead:
        return cls(
            severity=finding.severity,
            code=finding.code,
            message=finding.message,
            subject_uid=finding.subject_uid,
            impact_points=finding.impact_points,
        )


class ScoreComponentRead(_Frozen):
    category: HealthCategory
    score: float | None = Field(description="0–100; null = keine Daten für diese Kategorie")
    weight: float
    coverage: float = Field(description="Datenabdeckung 0–1")
    explanation: str
    findings: list[FindingRead]
    metrics: dict[str, float | int | None]

    @classmethod
    def from_domain(cls, component: ScoreComponent) -> ScoreComponentRead:
        return cls(
            category=component.category,
            score=component.score,
            weight=component.weight,
            coverage=component.coverage,
            explanation=component.explanation,
            findings=[FindingRead.from_domain(f) for f in component.findings],
            metrics=dict(component.metrics),
        )


class HealthScoreRead(_Frozen):
    id: int
    network_id: int
    snapshot_id: int | None
    computed_at: datetime
    total: float = Field(description="Gesamtpunktzahl 0–100")
    grade: Grade = Field(description="A ≥ 90, B ≥ 75, C ≥ 60, D ≥ 40, F < 40")
    coverage: float
    algorithm_version: str
    weights_name: str
    components: list[ScoreComponentRead]
    findings: list[FindingRead] = Field(description="Alle Befunde, schwerwiegendste zuerst")

    @classmethod
    def from_stored(cls, stored: StoredHealthScore) -> HealthScoreRead:
        score = stored.score
        return cls(
            id=stored.id,
            network_id=stored.network_id,
            snapshot_id=stored.snapshot_id,
            computed_at=stored.computed_at,
            total=score.total,
            grade=score.grade,
            coverage=score.coverage,
            algorithm_version=score.algorithm_version,
            weights_name=score.weights.name,
            components=[ScoreComponentRead.from_domain(c) for c in score.components],
            findings=[FindingRead.from_domain(f) for f in score.findings],
        )


class HealthScoreSummaryRead(_Frozen):
    id: int
    snapshot_id: int | None
    computed_at: datetime
    total: float
    grade: Grade
    category_scores: dict[HealthCategory, float | None]

    @classmethod
    def from_stored(cls, stored: StoredHealthScore) -> HealthScoreSummaryRead:
        return cls(
            id=stored.id,
            snapshot_id=stored.snapshot_id,
            computed_at=stored.computed_at,
            total=stored.score.total,
            grade=stored.score.grade,
            category_scores={c.category: c.score for c in stored.score.components},
        )


class HealthScorePageRead(_Frozen):
    items: list[HealthScoreSummaryRead]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_page(cls, page: HealthScorePage) -> HealthScorePageRead:
        return cls(
            items=[HealthScoreSummaryRead.from_stored(s) for s in page.items],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
        )
