"""Endpunkte für Mesh-Netzwerke und ihre AVM-Geräte."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from fmo.api.container import ServicesDep
from fmo.api.schemas.discovery import RegisterNetworkRequest
from fmo.api.schemas.networks import DeviceRead, MeshNetworkRead, NetworkDetailRead
from fmo.domain.models import Credentials, parse_lan_address

router = APIRouter(prefix="/networks", tags=["networks"])


@router.post(
    "",
    response_model=NetworkDetailRead,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": NetworkDetailRead, "description": "Netzwerk existierte bereits"}},
    summary="Netzwerk einrichten",
    description="Liest das Gerät per TR-064, legt das Mesh-Netzwerk mit allen AVM-Geräten an "
    "und speichert die Zugangsdaten im Credential Store des Betriebssystems. Ist das Mesh "
    "bereits bekannt, werden Zugangsdaten und Geräte aktualisiert (HTTP 200).",
)
def register_network(
    services: ServicesDep, body: RegisterNetworkRequest, response: Response
) -> NetworkDetailRead:
    address = parse_lan_address(body.ip_address)
    credentials = Credentials(username=body.username, password=body.password.get_secret_value())
    result = services.register_network.execute(address, credentials, body.name)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    response.headers["Location"] = f"/api/v1/networks/{result.network.id}"
    return NetworkDetailRead(
        network=MeshNetworkRead.model_validate(result.network),
        devices=[DeviceRead.model_validate(device) for device in result.devices],
    )


@router.get("", response_model=list[MeshNetworkRead], summary="Alle Netzwerke")
def list_networks(services: ServicesDep) -> list[MeshNetworkRead]:
    return [MeshNetworkRead.model_validate(n) for n in services.networks.list_networks()]


@router.get("/{network_id}", response_model=MeshNetworkRead, summary="Ein Netzwerk")
def get_network(network_id: int, services: ServicesDep) -> MeshNetworkRead:
    return MeshNetworkRead.model_validate(services.networks.get_network(network_id))


@router.delete(
    "/{network_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Netzwerk inkl. Historie und Zugangsdaten löschen",
)
def delete_network(network_id: int, services: ServicesDep) -> Response:
    services.networks.delete_network(network_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{network_id}/devices", response_model=list[DeviceRead], summary="AVM-Geräte des Netzwerks"
)
def list_devices(network_id: int, services: ServicesDep) -> list[DeviceRead]:
    return [DeviceRead.model_validate(d) for d in services.networks.list_devices(network_id)]


@router.post(
    "/{network_id}/devices/refresh",
    response_model=list[DeviceRead],
    summary="Geräteinformationen neu auslesen",
    description="Nutzt die gespeicherten Zugangsdaten und liest alle AVM-Geräte erneut.",
)
def refresh_devices(network_id: int, services: ServicesDep) -> list[DeviceRead]:
    result = services.refresh_network.execute(network_id)
    return [DeviceRead.model_validate(device) for device in result.devices]
