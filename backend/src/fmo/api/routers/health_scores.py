"""Endpunkte des Health-Scores."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from fmo.api.container import ServicesDep
from fmo.api.schemas.health_score import HealthScorePageRead, HealthScoreRead

router = APIRouter(prefix="/networks/{network_id}/health-scores", tags=["health-score"])


@router.post(
    "",
    response_model=HealthScoreRead,
    status_code=status.HTTP_201_CREATED,
    summary="Health-Score berechnen",
    description="Bewertet den neuesten Topologie-Snapshot (oder `snapshot_id`). Mit "
    "`refresh=true` wird die Topologie vorher per TR-064 neu gelesen.",
)
def compute_health_score(
    network_id: int,
    services: ServicesDep,
    response: Response,
    refresh: Annotated[bool, Query(description="Topologie vorher neu auslesen")] = False,
    snapshot_id: Annotated[int | None, Query(ge=1)] = None,
) -> HealthScoreRead:
    stored = services.compute_health.execute(network_id, snapshot_id=snapshot_id, refresh=refresh)
    response.headers["Location"] = f"/api/v1/networks/{network_id}/health-scores/{stored.id}"
    return HealthScoreRead.from_stored(stored)


@router.get("/latest", response_model=HealthScoreRead, summary="Letzter Health-Score")
def get_latest_health_score(network_id: int, services: ServicesDep) -> HealthScoreRead:
    return HealthScoreRead.from_stored(services.health.latest(network_id))


@router.get("", response_model=HealthScorePageRead, summary="Verlauf der Health-Scores")
def list_health_scores(
    network_id: int,
    services: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HealthScorePageRead:
    return HealthScorePageRead.from_page(
        services.health.list_scores(network_id, limit=limit, offset=offset)
    )


@router.get("/{score_id}", response_model=HealthScoreRead, summary="Einzelner Health-Score")
def get_health_score(network_id: int, score_id: int, services: ServicesDep) -> HealthScoreRead:
    return HealthScoreRead.from_stored(services.health.get(network_id, score_id))
