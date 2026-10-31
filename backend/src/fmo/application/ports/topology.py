"""Port für das Auslesen der Mesh-Topologie."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from fmo.application.ports.discovery import IPAddress
from fmo.domain.models import Credentials, DiscoveredDevice, MeshObservation


@dataclass(frozen=True, slots=True)
class TopologyReading:
    """Ergebnis eines Topologie-Abrufs."""

    observation: MeshObservation
    device: DiscoveredDevice
    """Das angesprochene Gerät (Fallback-Wurzel, falls kein Mesh Master gemeldet wird)."""
    mesh_available: bool


class MeshTopologyPort(Protocol):
    def read_topology(self, address: IPAddress, credentials: Credentials) -> TopologyReading:
        """Liest Mesh-Liste und Host-Tabelle.

        Raises:
            DeviceUnreachableError, DeviceAuthenticationError
        """
        ...

    def read_raw_mesh_list(self, address: IPAddress, credentials: Credentials) -> dict[str, Any]:
        """Unveränderte Mesh-Liste (für Diagnose-Exporte; vor Weitergabe anonymisieren)."""
        ...
