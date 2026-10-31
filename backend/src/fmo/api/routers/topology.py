"""Endpunkte der Mesh-Topologie."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from fmo.api.container import ServicesDep
from fmo.api.schemas.topology import SnapshotPageRead, TopologyRead

router = APIRouter(prefix="/networks/{network_id}/topology", tags=["topology"])

IncludeClients = Annotated[
    bool, Query(description="false = nur AVM-Infrastruktur und Backbone-Verbindungen")
]


@router.post(
    "/refresh",
    response_model=TopologyRead,
    status_code=status.HTTP_201_CREATED,
    summary="Topologie neu auslesen und als Snapshot speichern",
    description="Liest Mesh-Liste und Host-Tabelle per TR-064 mit den gespeicherten "
    "Zugangsdaten, aktualisiert das Geräteinventar und speichert einen Snapshot. "
    "Dauert je nach Netz einige Sekunden.",
)
def refresh_topology(
    network_id: int,
    services: ServicesDep,
    response: Response,
    include_clients: IncludeClients = True,
) -> TopologyRead:
    stored = services.refresh_topology.execute(network_id)
    response.headers["Location"] = (
        f"/api/v1/networks/{network_id}/topology/snapshots/{stored.summary.id}"
    )
    return TopologyRead.from_stored(stored, include_clients=include_clients)


@router.get("", response_model=TopologyRead, summary="Aktuelle (zuletzt erfasste) Topologie")
def get_latest_topology(
    network_id: int, services: ServicesDep, include_clients: IncludeClients = True
) -> TopologyRead:
    return TopologyRead.from_stored(
        services.topology.latest(network_id), include_clients=include_clients
    )


@router.get("/snapshots", response_model=SnapshotPageRead, summary="Snapshot-Historie")
def list_snapshots(
    network_id: int,
    services: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SnapshotPageRead:
    page = services.topology.list_snapshots(network_id, limit=limit, offset=offset)
    return SnapshotPageRead.from_page(page)


@router.get(
    "/snapshots/{snapshot_id}", response_model=TopologyRead, summary="Historischer Snapshot"
)
def get_snapshot(
    network_id: int,
    snapshot_id: int,
    services: ServicesDep,
    include_clients: IncludeClients = True,
) -> TopologyRead:
    return TopologyRead.from_stored(
        services.topology.get(network_id, snapshot_id), include_clients=include_clients
    )
