"""Endpunkte für Empfehlungen und Standortberatung."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from fmo.api.container import ServicesDep
from fmo.api.schemas.recommendations import (
    PlacementAdviceRead,
    RecommendationRead,
    RecommendationRunRead,
    RecommendationStatusUpdate,
)
from fmo.domain.models import RecommendationStatus

router = APIRouter(prefix="/networks/{network_id}", tags=["recommendations"])


@router.post(
    "/recommendations/refresh",
    response_model=RecommendationRunRead,
    summary="Empfehlungen neu berechnen",
    description="Berechnet den Health-Score des neuesten Snapshots (mit `refresh_topology=true` "
    "vorher neu ausgelesen) und gleicht die Empfehlungen ab: neue werden geöffnet, nicht mehr "
    "zutreffende automatisch geschlossen, verworfene bleiben verworfen.",
)
def refresh_recommendations(
    network_id: int,
    services: ServicesDep,
    refresh_topology: Annotated[bool, Query()] = False,
    include_closed: Annotated[bool, Query(description="auch erledigte/verworfene liefern")] = False,
) -> RecommendationRunRead:
    run = services.generate_recommendations.execute(network_id, refresh_topology=refresh_topology)
    return RecommendationRunRead.from_run(run, open_only=not include_closed)


@router.get(
    "/recommendations",
    response_model=list[RecommendationRead],
    summary="Empfehlungen (Standard: offene), wichtigste zuerst",
)
def list_recommendations(
    network_id: int,
    services: ServicesDep,
    status: Annotated[
        list[RecommendationStatus] | None,
        Query(description="Filter; mehrfach angebbar. Standard: open"),
    ] = None,
) -> list[RecommendationRead]:
    statuses = status or [RecommendationStatus.OPEN]
    return [
        RecommendationRead.from_stored(r)
        for r in services.recommendations.list(network_id, statuses)
    ]


@router.patch(
    "/recommendations/{recommendation_id}",
    response_model=RecommendationRead,
    summary="Status einer Empfehlung ändern (open, done, dismissed)",
)
def update_recommendation(
    network_id: int,
    recommendation_id: int,
    body: RecommendationStatusUpdate,
    services: ServicesDep,
) -> RecommendationRead:
    stored = services.recommendations.set_status(network_id, recommendation_id, body.status)
    return RecommendationRead.from_stored(stored)


@router.get(
    "/placement",
    response_model=list[PlacementAdviceRead],
    summary="Standortberatung für alle Repeater (neuester Snapshot)",
)
def get_placement(network_id: int, services: ServicesDep) -> list[PlacementAdviceRead]:
    return [PlacementAdviceRead.from_domain(a) for a in services.placement.advise(network_id)]
