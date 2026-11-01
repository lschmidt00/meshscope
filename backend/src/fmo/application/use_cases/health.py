"""Use Cases des Health-Scores."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import pairwise

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.repositories import SnapshotSummary, StoredHealthScore
from fmo.application.use_cases.networks import UnitOfWorkFactory, require_network
from fmo.application.use_cases.topology import RefreshTopology
from fmo.core.errors import NotFoundError
from fmo.domain.models import HealthHistory, Topology
from fmo.domain.scoring.scorer import HealthScorer

logger = logging.getLogger(__name__)

HISTORY_WINDOW_HOURS = 24
MAX_PAGE_SIZE = 200


def history_from_summaries(
    summaries: Sequence[SnapshotSummary], *, window_hours: int = HISTORY_WINDOW_HOURS
) -> HealthHistory:
    """Zählt Strukturwechsel zwischen zeitlich aufeinanderfolgenden Snapshots."""
    ordered = sorted(summaries, key=lambda s: (s.captured_at, s.id))
    changes = sum(
        1
        for previous, current in pairwise(ordered)
        if previous.structure_hash != current.structure_hash
    )
    return HealthHistory(
        snapshot_count=len(ordered), structure_changes=changes, window_hours=window_hours
    )


@dataclass(frozen=True, slots=True)
class HealthEvaluation:
    stored: StoredHealthScore
    topology: Topology
    history: HealthHistory


class ComputeHealthScore:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: ClockPort,
        scorer: HealthScorer,
        refresh: RefreshTopology,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._scorer = scorer
        self._refresh = refresh

    def execute(
        self, network_id: int, *, snapshot_id: int | None = None, refresh: bool = False
    ) -> StoredHealthScore:
        """Bewertet einen Snapshot (Standard: den neuesten) und speichert das Ergebnis.

        Mit ``refresh=True`` wird die Topologie vorher neu gelesen.
        """
        return self.evaluate(network_id, snapshot_id=snapshot_id, refresh=refresh).stored

    def evaluate(
        self, network_id: int, *, snapshot_id: int | None = None, refresh: bool = False
    ) -> HealthEvaluation:
        """Wie ``execute``, liefert zusätzlich die bewertete Topologie und den Verlauf."""
        if refresh:
            snapshot_id = self._refresh.execute(network_id).summary.id
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            snapshot = (
                uow.topology.get(network_id, snapshot_id)
                if snapshot_id is not None
                else uow.topology.latest(network_id)
            )
            if snapshot is None:
                raise NotFoundError(
                    "Es liegt keine Topologie vor. Bitte zuerst die Topologie auslesen.",
                    details={"network_id": network_id, "snapshot_id": snapshot_id},
                )
            captured = snapshot.summary.captured_at
            summaries = uow.topology.summaries_between(
                network_id, captured - timedelta(hours=HISTORY_WINDOW_HOURS), captured
            )
        history = history_from_summaries(summaries)
        score = self._scorer.score(snapshot.topology, history)
        with self._uow_factory() as uow:
            stored = uow.health.save(network_id, snapshot.summary.id, score, self._clock.now())
        logger.info(
            "Health-Score berechnet",
            extra={"network_id": network_id, "total": score.total, "grade": score.grade.value},
        )
        return HealthEvaluation(stored=stored, topology=snapshot.topology, history=history)


@dataclass(frozen=True, slots=True)
class HealthScorePage:
    items: list[StoredHealthScore]
    total: int
    limit: int
    offset: int


class HealthQueries:
    def __init__(self, *, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    def latest(self, network_id: int) -> StoredHealthScore:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            stored = uow.health.latest(network_id)
        if stored is None:
            raise NotFoundError(
                "Für dieses Netzwerk wurde noch kein Health-Score berechnet.",
                details={"network_id": network_id},
            )
        return stored

    def get(self, network_id: int, score_id: int) -> StoredHealthScore:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            stored = uow.health.get(network_id, score_id)
        if stored is None:
            raise NotFoundError(
                f"Health-Score {score_id} wurde nicht gefunden.",
                details={"network_id": network_id, "score_id": score_id},
            )
        return stored

    def list_scores(self, network_id: int, *, limit: int = 50, offset: int = 0) -> HealthScorePage:
        limit = max(1, min(limit, MAX_PAGE_SIZE))
        offset = max(0, offset)
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            items = uow.health.list_recent(network_id, limit=limit, offset=offset)
            total = uow.health.count(network_id)
        return HealthScorePage(items=items, total=total, limit=limit, offset=offset)
