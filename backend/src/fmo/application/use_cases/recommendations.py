"""Use Cases für Optimierungsempfehlungen und Standortberatung."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.repositories import StoredHealthScore, StoredRecommendation
from fmo.application.use_cases.health import ComputeHealthScore
from fmo.application.use_cases.networks import UnitOfWorkFactory, require_network
from fmo.core.errors import NotFoundError, ValidationError
from fmo.domain.models import PlacementAdvice, RecommendationStatus
from fmo.domain.monitoring.metrics import extract_measurements
from fmo.domain.placement.advisor import advise
from fmo.domain.recommendations.engine import RecommendationEngine

logger = logging.getLogger(__name__)

USER_SETTABLE = frozenset(
    {RecommendationStatus.OPEN, RecommendationStatus.DONE, RecommendationStatus.DISMISSED}
)


@dataclass(frozen=True, slots=True)
class RecommendationRun:
    health: StoredHealthScore
    recommendations: list[StoredRecommendation]
    """Alle Empfehlungen des Netzwerks nach dem Abgleich (inkl. erledigter/verworfener)."""


class GenerateRecommendations:
    """Bewertet das Netz neu und gleicht die Empfehlungen mit dem gespeicherten Stand ab.

    Mit ``refresh_topology=True`` ist das ein vollständiger Messlauf: Topologie lesen,
    Health-Score, Empfehlungen und Messwerte speichern (manuell und durch den Scheduler).
    """

    def __init__(
        self,
        *,
        compute_health: ComputeHealthScore,
        uow_factory: UnitOfWorkFactory,
        clock: ClockPort,
        engine: RecommendationEngine,
    ) -> None:
        self._compute_health = compute_health
        self._uow_factory = uow_factory
        self._clock = clock
        self._engine = engine

    def execute(self, network_id: int, *, refresh_topology: bool = False) -> RecommendationRun:
        evaluation = self._compute_health.evaluate(network_id, refresh=refresh_topology)
        recommendations = self._engine.recommend(
            evaluation.topology, evaluation.stored.score, evaluation.history
        )
        with self._uow_factory() as uow:
            stored = uow.recommendations.sync(
                network_id, evaluation.stored.id, recommendations, self._clock.now()
            )
            if refresh_topology:
                # Nur frisch gelesene Daten werden als Messwerte gespeichert (keine Duplikate).
                points = extract_measurements(
                    evaluation.topology, evaluation.stored.score, evaluation.stored.computed_at
                )
                uow.measurements.add_many(network_id, points)
        logger.info(
            "Empfehlungen aktualisiert",
            extra={"network_id": network_id, "count": len(recommendations)},
        )
        return RecommendationRun(health=evaluation.stored, recommendations=stored)


class RecommendationQueries:
    def __init__(self, *, uow_factory: UnitOfWorkFactory, clock: ClockPort) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    def list(
        self, network_id: int, statuses: Sequence[RecommendationStatus] | None = None
    ) -> list[StoredRecommendation]:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            return uow.recommendations.list(network_id, statuses)

    def set_status(
        self, network_id: int, recommendation_id: int, status: RecommendationStatus
    ) -> StoredRecommendation:
        if status not in USER_SETTABLE:
            msg = "Der Status kann nur auf open, done oder dismissed gesetzt werden."
            raise ValidationError(msg, details={"status": status.value})
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            stored = uow.recommendations.set_status(
                network_id, recommendation_id, status, self._clock.now()
            )
        if stored is None:
            raise NotFoundError(
                f"Empfehlung {recommendation_id} wurde nicht gefunden.",
                details={"network_id": network_id, "recommendation_id": recommendation_id},
            )
        return stored


class PlacementQueries:
    """Standortberatung auf Basis des neuesten Topologie-Snapshots (wird nicht gespeichert)."""

    def __init__(self, *, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    def advise(self, network_id: int) -> list[PlacementAdvice]:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            snapshot = uow.topology.latest(network_id)
        if snapshot is None:
            raise NotFoundError(
                "Es liegt keine Topologie vor. Bitte zuerst die Topologie auslesen.",
                details={"network_id": network_id},
            )
        return advise(snapshot.topology)
