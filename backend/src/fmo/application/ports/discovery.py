"""Ports der Geräteerkennung."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from fmo.domain.models import (
    Credentials,
    DeviceDescription,
    DiscoveredDevice,
    MacAddress,
    NetworkInterface,
)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


@dataclass(frozen=True, slots=True)
class SsdpResponse:
    """Relevante Header einer SSDP-Antwort."""

    sender: ipaddress.IPv4Address
    location: str
    search_target: str | None
    usn: str | None
    server: str | None


class NetworkInterfacePort(Protocol):
    def list_ipv4_interfaces(self) -> list[NetworkInterface]:
        """Aktive, nicht-virtuelle IPv4-Schnittstellen mit privatem Adressbereich."""
        ...


class SsdpSearchPort(Protocol):
    async def search(
        self, interfaces: Sequence[NetworkInterface], timeout_s: float
    ) -> list[SsdpResponse]:
        """Sendet M-SEARCH auf allen Schnittstellen und sammelt Antworten bis zum Timeout."""
        ...


class HostResolverPort(Protocol):
    async def resolve(self, hostname: str, timeout_s: float) -> list[ipaddress.IPv4Address]:
        """Löst einen Hostnamen auf; leere Liste, wenn nicht auflösbar."""
        ...


class PortProbePort(Protocol):
    async def probe(
        self, addresses: Iterable[ipaddress.IPv4Address], port: int, timeout_s: float
    ) -> list[ipaddress.IPv4Address]:
        """Liefert alle Adressen, auf denen ``port`` eine TCP-Verbindung annimmt."""
        ...


class DescriptionPort(Protocol):
    async def fetch(self, address: IPAddress, timeout_s: float) -> DeviceDescription | None:
        """Lädt ``tr64desc.xml``; ``None``, wenn nicht vorhanden oder kein TR-064-Gerät."""
        ...


class MacLookupPort(Protocol):
    def lookup(self, address: IPAddress) -> MacAddress | None:
        """MAC-Adresse aus dem ARP-/Neighbor-Cache des Betriebssystems."""
        ...


class Tr064InspectorPort(Protocol):
    """Authentifizierter Lesezugriff auf ein FRITZ!-Gerät über TR-064."""

    def inspect(self, address: IPAddress, credentials: Credentials) -> list[DiscoveredDevice]:
        """Liest das Gerät selbst und – sofern verfügbar – alle AVM-Knoten der Mesh-Liste.

        Das angesprochene Gerät steht an erster Stelle der Ergebnisliste.

        Raises:
            DeviceUnreachableError: Gerät nicht erreichbar oder kein TR-064.
            DeviceAuthenticationError: Zugangsdaten abgelehnt.
        """
        ...
