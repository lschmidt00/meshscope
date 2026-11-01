"""SQLAlchemy-Implementierung des ``RecommendationRepositoryPort``."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from fmo.application.ports.repositories import StoredRecommendation
from fmo.domain.models import Recommendation, RecommendationStatus
from fmo.infrastructure.persistence.orm import RecommendationRow

_REOPEN = {RecommendationStatus.DONE, RecommendationStatus.RESOLVED}


class SqlRecommendationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def sync(
        self,
        network_id: int,
        health_score_id: int | None,
        recommendations: Sequence[Recommendation],
        now: datetime,
    ) -> list[StoredRecommendation]:
        existing = {
            row.fingerprint: row
            for row in self._session.scalars(
                select(RecommendationRow).where(RecommendationRow.network_id == network_id)
            )
        }
        seen: set[str] = set()
        for recommendation in recommendations:
            fingerprint = recommendation.fingerprint
            seen.add(fingerprint)
            row = existing.get(fingerprint)
            if row is None:
                row = RecommendationRow(
                    network_id=network_id,
                    fingerprint=fingerprint,
                    status=RecommendationStatus.OPEN,
                    created_at=now,
                )
                self._session.add(row)
                existing[fingerprint] = row
            elif row.status in _REOPEN:
                row.status = RecommendationStatus.OPEN
                row.resolved_at = None
            _apply(row, recommendation, health_score_id, now)
        for fingerprint, row in existing.items():
            if fingerprint not in seen and row.status is RecommendationStatus.OPEN:
                row.status = RecommendationStatus.RESOLVED
                row.resolved_at = now
                row.updated_at = now
        self._session.flush()
        return self.list(network_id)

    def list(
        self, network_id: int, statuses: Sequence[RecommendationStatus] | None = None
    ) -> list[StoredRecommendation]:
        query = select(RecommendationRow).where(RecommendationRow.network_id == network_id)
        if statuses:
            query = query.where(RecommendationRow.status.in_(list(statuses)))
        rows = [_to_stored(row) for row in self._session.scalars(query)]
        return sorted(
            rows,
            key=lambda s: (
                s.recommendation.priority.rank,
                -(s.recommendation.expected_gain_points or 0.0),
                s.id,
            ),
        )

    def get(self, network_id: int, recommendation_id: int) -> StoredRecommendation | None:
        row = self._row(network_id, recommendation_id)
        return _to_stored(row) if row else None

    def set_status(
        self, network_id: int, recommendation_id: int, status: RecommendationStatus, now: datetime
    ) -> StoredRecommendation | None:
        row = self._row(network_id, recommendation_id)
        if row is None:
            return None
        row.status = status
        row.updated_at = now
        row.resolved_at = now if status is not RecommendationStatus.OPEN else None
        self._session.flush()
        return _to_stored(row)

    def _row(self, network_id: int, recommendation_id: int) -> RecommendationRow | None:
        return self._session.scalars(
            select(RecommendationRow).where(
                RecommendationRow.network_id == network_id,
                RecommendationRow.id == recommendation_id,
            )
        ).one_or_none()


def _apply(
    row: RecommendationRow,
    recommendation: Recommendation,
    health_score_id: int | None,
    now: datetime,
) -> None:
    row.health_score_id = health_score_id
    row.rule_id = recommendation.rule_id
    row.priority = recommendation.priority
    row.category = recommendation.category
    row.title = recommendation.title[:200]
    row.description = recommendation.description
    row.actions_json = list(recommendation.actions)
    row.subject_key = recommendation.subject_key
    row.subject_label = recommendation.subject_label
    row.expected_gain_points = recommendation.expected_gain_points
    row.evidence_json = dict(recommendation.evidence)
    row.updated_at = now


def _to_stored(row: RecommendationRow) -> StoredRecommendation:
    return StoredRecommendation(
        id=row.id,
        network_id=row.network_id,
        status=row.status,
        recommendation=Recommendation(
            rule_id=row.rule_id,
            priority=row.priority,
            category=row.category,
            title=row.title,
            description=row.description,
            actions=tuple(row.actions_json),
            subject_key=row.subject_key,
            subject_label=row.subject_label,
            expected_gain_points=row.expected_gain_points,
            evidence=dict(row.evidence_json),
        ),
        created_at=row.created_at,
        updated_at=row.updated_at,
        resolved_at=row.resolved_at,
    )
