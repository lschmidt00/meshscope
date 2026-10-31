"""Domänenmodelle der Geräteerkennung."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field, replace
from enum import StrEnum

from fmo.core.errors import ValidationError
from fmo.domain.models.device import DeviceType, MeshRole
from fmo.domain.models.mac import MacAddress

TR064_PORT = 49000
TR064_TLS_PORT = 49443


class DiscoverySource(StrEnum):
    """Wie ein Gerät gefunden bzw. angereichert wurde."""

    SSDP = "ssdp"
    """UPnP/SSDP-Antwort auf M-SEARCH (Multicast 239.255.255.250:1900)."""

    DNS = "dns"
    """Namensauflösung von ``fritz.box``."""

    PORT_PROBE = "port_probe"
    """Offener TR-064-Port (49000) bei einem Subnetz-Scan."""

    DESCRIPTION = "description"
    """Öffentliche Gerätebeschreibung ``tr64desc.xml`` (ohne Anmeldung)."""

    TR064 = "tr064"
    """Authentifizierter TR-064-Zugriff (DeviceInfo)."""

    MESH_LIST = "mesh_list"
    """Mesh-Topologie des Mesh Masters (authentifiziert)."""

    ARP_CACHE = "arp_cache"
    """MAC-Adresse aus dem ARP-Cache des Betriebssystems."""


@dataclass(frozen=True, slots=True)
class NetworkInterface:
    """IPv4-Schnittstelle des Analyse-PCs."""

    name: str
    address: ipaddress.IPv4Address
    network: ipaddress.IPv4Network
    mac: MacAddress | None = None

    @property
    def host_count(self) -> int:
        return max(self.network.num_addresses - 2, 0)


@dataclass(frozen=True, slots=True)
class DeviceDescription:
    """Inhalt der öffentlichen TR-064-Gerätebeschreibung (``tr64desc.xml``)."""

    friendly_name: str | None
    manufacturer: str | None
    model_name: str | None
    model_number: str | None
    serial_number: str | None
    udn: str | None
    firmware_version: str | None
    firmware_display: str | None
    hardware_code: str | None


@dataclass(frozen=True, slots=True)
class DiscoveredDevice:
    """Ein erkanntes AVM-Gerät mit allen bisher bekannten Eigenschaften.

    Instanzen sind unveränderlich; ``merge`` kombiniert Erkenntnisse aus mehreren Quellen.
    """

    ip_address: ipaddress.IPv4Address | ipaddress.IPv6Address | None
    mac: MacAddress | None = None
    model: str | None = None
    friendly_name: str | None = None
    manufacturer: str | None = None
    firmware_version: str | None = None
    hardware_version: str | None = None
    serial_number: str | None = None
    udn: str | None = None
    device_type: DeviceType = DeviceType.UNKNOWN
    mesh_role: MeshRole = MeshRole.UNKNOWN
    tr064_available: bool = False
    sources: frozenset[DiscoverySource] = field(default_factory=frozenset)

    @property
    def identity(self) -> str:
        """Stabiler Schlüssel zum Zusammenführen: MAC, sonst UDN, sonst IP."""
        if self.mac is not None:
            return f"mac:{self.mac}"
        if self.udn:
            return f"udn:{self.udn.lower()}"
        return f"ip:{self.ip_address}"

    def merge(self, other: DiscoveredDevice) -> DiscoveredDevice:
        """Kombiniert zwei Beobachtungen desselben Geräts.

        Bekannte Werte haben Vorrang vor unbekannten; bei zwei bekannten Werten gewinnt
        ``other`` (die jüngere bzw. verlässlichere Quelle, z. B. authentifiziertes TR-064).
        """
        return replace(
            self,
            ip_address=other.ip_address or self.ip_address,
            mac=other.mac or self.mac,
            model=other.model or self.model,
            friendly_name=other.friendly_name or self.friendly_name,
            manufacturer=other.manufacturer or self.manufacturer,
            firmware_version=other.firmware_version or self.firmware_version,
            hardware_version=other.hardware_version or self.hardware_version,
            serial_number=other.serial_number or self.serial_number,
            udn=other.udn or self.udn,
            device_type=(
                other.device_type
                if other.device_type is not DeviceType.UNKNOWN
                else self.device_type
            ),
            mesh_role=other.mesh_role
            if other.mesh_role is not MeshRole.UNKNOWN
            else self.mesh_role,
            tr064_available=self.tr064_available or other.tr064_available,
            sources=self.sources | other.sources,
        )


@dataclass(frozen=True, slots=True)
class Credentials:
    """Zugangsdaten für TR-064. Das Passwort erscheint nie in ``repr``/``str``."""

    username: str | None
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self.password:
            msg = "Das Passwort darf nicht leer sein."
            raise ValidationError(msg)

    def __str__(self) -> str:
        return f"Credentials(username={self.username!r}, password=***)"


def parse_lan_address(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Parst eine IP-Adresse und erlaubt nur lokale Ziele.

    Schutz gegen Missbrauch des Backends als Werkzeug für Anfragen ins Internet (SSRF):
    Erlaubt sind private Bereiche (RFC 1918, ULA ``fc00::/7``) und Link-Local.
    """
    try:
        address = ipaddress.ip_address(raw.strip())
    except ValueError as exc:
        raise ValidationError(f"Ungültige IP-Adresse: {raw!r}") from exc
    if address.is_loopback or address.is_multicast or address.is_unspecified:
        raise ValidationError(f"Adresse {address} ist kein Gerät im lokalen Netz.")
    if not (address.is_private or address.is_link_local):
        raise ValidationError(
            f"Adresse {address} liegt nicht in einem lokalen Netz; aus Sicherheitsgründen "
            "werden nur private Adressen angesprochen."
        )
    return address
