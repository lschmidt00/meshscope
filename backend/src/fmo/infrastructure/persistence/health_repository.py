"""SQLAlchemy-Implementierung des ``HealthRepositoryPort``."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session, selectinload

from fmo.application.ports.repositories import StoredHealthScore
from fmo.domain.models import (
    Finding,
    HealthCategory,
    HealthScore,
    ScoreComponent,
    ScoringWeights,
    Severity,
)
from fmo.domain.monitoring.retention import ScoreRef
from fmo.infrastructure.persistence.orm import HealthScoreComponentRow, HealthScoreRow


class SqlHealthRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def save(
        self, network_id: int, snapshot_id: int | None, score: HealthScore, computed_at: datetime
    ) -> StoredHealthScore:
        weights = score.weights
        row = HealthScoreRow(
            network_id=network_id,
            snapshot_id=snapshot_id,
            computed_at=computed_at,
            total=score.total,
            grade=score.grade,
            coverage=score.coverage,
            algorithm_version=score.algorithm_version,
            weights_json={
                "name": weights.name,
                **{k.value: v for k, v in weights.as_mapping().items()},
            },
        )
        for component in score.components:
            row.components.append(
                HealthScoreComponentRow(
                    category=component.category,
                    score=component.score,
                    weight=component.weight,
                    coverage=component.coverage,
                    explanation=component.explanation,
                    findings_json=[_finding_to_json(f) for f in component.findings],
                    metrics_json=dict(component.metrics),
                )
            )
        self._session.add(row)
        self._session.flush()
        return _to_stored(row)

    def latest(self, network_id: int) -> StoredHealthScore | None:
        row = self._session.scalars(
            self._query()
            .where(HealthScoreRow.network_id == network_id)
            .order_by(HealthScoreRow.computed_at.desc(), HealthScoreRow.id.desc())
            .limit(1)
        ).one_or_none()
        return _to_stored(row) if row else None

    def get(self, network_id: int, score_id: int) -> StoredHealthScore | None:
        row = self._session.scalars(
            self._query().where(
                HealthScoreRow.network_id == network_id, HealthScoreRow.id == score_id
            )
        ).one_or_none()
        return _to_stored(row) if row else None

    def list_recent(self, network_id: int, *, limit: int, offset: int) -> list[StoredHealthScore]:
        rows = self._session.scalars(
            self._query()
            .where(HealthScoreRow.network_id == network_id)
            .order_by(HealthScoreRow.computed_at.desc(), HealthScoreRow.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [_to_stored(row) for row in rows]

    def count(self, network_id: int) -> int:
        return int(
            self._session.scalar(
                select(func.count())
                .select_from(HealthScoreRow)
                .where(HealthScoreRow.network_id == network_id)
            )
            or 0
        )

    def score_refs(self, network_id: int, before: datetime) -> list[ScoreRef]:
        rows = self._session.execute(
            select(HealthScoreRow.id, HealthScoreRow.computed_at)
            .where(HealthScoreRow.network_id == network_id, HealthScoreRow.computed_at < before)
            .order_by(HealthScoreRow.computed_at, HealthScoreRow.id)
        )
        return [
            ScoreRef(
                id=row_id, computed_at=computed if computed.tzinfo else computed.replace(tzinfo=UTC)
            )
            for row_id, computed in rows
        ]

    def delete_scores(self, score_ids: Sequence[int]) -> int:
        total = 0
        ids = list(score_ids)
        for start in range(0, len(ids), 500):
            result = self._session.execute(
                delete(HealthScoreRow).where(HealthScoreRow.id.in_(ids[start : start + 500]))
            )
            total += result.rowcount or 0  # type: ignore[attr-defined]
        return total

    @staticmethod
    def _query() -> Select[tuple[HealthScoreRow]]:
        return select(HealthScoreRow).options(selectinload(HealthScoreRow.components))


def _finding_to_json(finding: Finding) -> dict[str, Any]:
    return {
        "severity": finding.severity.value,
        "code": finding.code,
        "message": finding.message,
        "subject_uid": finding.subject_uid,
        "impact_points": finding.impact_points,
    }


def _finding_from_json(data: dict[str, Any]) -> Finding:
    return Finding(
        severity=Severity(data["severity"]),
        code=str(data["code"]),
        message=str(data["message"]),
        subject_uid=data.get("subject_uid"),
        impact_points=float(data.get("impact_points") or 0.0),
    )


def _to_stored(row: HealthScoreRow) -> StoredHealthScore:
    raw_weights = dict(row.weights_json)
    name = str(raw_weights.pop("name", "v1"))
    weights = ScoringWeights(name=name, **{k: float(v) for k, v in raw_weights.items()})
    components = tuple(
        ScoreComponent(
            category=component.category,
            score=component.score,
            weight=component.weight,
            explanation=component.explanation,
            findings=tuple(_finding_from_json(f) for f in component.findings_json),
            metrics=dict(component.metrics_json),
            coverage=component.coverage,
        )
        for component in row.components
    )
    order = list(HealthCategory)
    components = tuple(sorted(components, key=lambda c: order.index(c.category)))
    return StoredHealthScore(
        id=row.id,
        network_id=row.network_id,
        snapshot_id=row.snapshot_id,
        computed_at=row.computed_at,
        score=HealthScore(
            total=row.total,
            grade=row.grade,
            components=components,
            weights=weights,
            coverage=row.coverage,
            algorithm_version=row.algorithm_version,
        ),
    )
