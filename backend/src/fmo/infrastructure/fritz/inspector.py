"""Authentifizierter TR-064-Lesezugriff über ``fritzconnection``.

Nur lesende Aktionen werden aufgerufen (Sicherheitskonzept: read-only by default).
``fritzconnection`` arbeitet synchron; Aufrufer im Event-Loop nutzen ``asyncio.to_thread``.

Hinweis TLS: ``fritzconnection`` prüft das (selbstsignierte) Zertifikat der FRITZ!Box nicht.
Die Zugangsdaten sind dennoch geschützt, weil TR-064 HTTP-Digest-Authentifizierung nutzt
(das Passwort wird nie übertragen). Zertifikats-Pinning (TOFU) folgt als eigener Schritt.
"""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any, Final

import requests
import urllib3
from fritzconnection import FritzConnection
from fritzconnection.core.exceptions import (
    FritzAuthorizationError,
    FritzConnectionException,
)
from fritzconnection.lib.fritzhosts import FritzHosts

from fmo.application.ports.discovery import IPAddress
from fmo.core.errors import DeviceAuthenticationError, DeviceUnreachableError, ValidationError
from fmo.domain.discovery.classification import classify_device_type, normalize_firmware_version
from fmo.domain.models import (
    Credentials,
    DiscoveredDevice,
    DiscoverySource,
    MacAddress,
    parse_lan_address,
)
from fmo.infrastructure.fritz.meshlist import parse_mesh_nodes

logger = logging.getLogger(__name__)

ConnectionFactory = Callable[..., Any]

_READ_ONLY_ACTIONS: Final = frozenset(
    {
        ("DeviceInfo1", "GetInfo"),
        ("LANEthernetInterfaceConfig1", "GetInfo"),
        ("Hosts1", "X_AVM-DE_GetMeshListPath"),
        ("Hosts1", "GetSpecificHostEntry"),
    }
)


class FritzConnectionInspector:
    """Implementiert ``Tr064InspectorPort``."""

    def __init__(
        self,
        *,
        timeout_s: float = 10.0,
        use_tls: bool = False,
        connection_factory: ConnectionFactory = FritzConnection,
        hosts_factory: Callable[..., Any] = FritzHosts,
    ) -> None:
        self._timeout_s = timeout_s
        self._use_tls = use_tls
        self._connection_factory = connection_factory
        self._hosts_factory = hosts_factory
        if use_tls:
            # fritzconnection verbindet mit verify=False (siehe Modul-Doku); die zugehörige
            # Warnung bei jedem Aufruf wäre reines Rauschen im Log.
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def inspect(self, address: IPAddress, credentials: Credentials) -> list[DiscoveredDevice]:
        connection = self._connect(address, credentials)
        own = self._read_own_device(connection, address)
        mesh = self._read_mesh(connection)
        return combine_own_and_mesh(own, mesh)

    # --- Verbindung -------------------------------------------------------
    def _connect(self, address: IPAddress, credentials: Credentials) -> Any:
        host = f"[{address}]" if isinstance(address, ipaddress.IPv6Address) else str(address)
        try:
            return self._connection_factory(
                address=host,
                user=credentials.username,
                password=credentials.password,
                timeout=self._timeout_s,
                use_tls=self._use_tls,
                use_cache=False,
            )
        except FritzAuthorizationError as exc:
            raise DeviceAuthenticationError(details={"address": str(address)}) from exc
        except (requests.RequestException, FritzConnectionException, OSError) as exc:
            raise DeviceUnreachableError(
                f"FRITZ!-Gerät unter {address} ist per TR-064 nicht erreichbar.",
                details={"address": str(address), "reason": type(exc).__name__},
            ) from exc

    def _call(self, connection: Any, service: str, action: str, **arguments: Any) -> Any:
        if (service, action) not in _READ_ONLY_ACTIONS:  # pragma: no cover - Schutzmechanismus
            msg = f"TR-064-Aktion {service}:{action} ist nicht freigegeben (read-only)."
            raise PermissionError(msg)
        try:
            return connection.call_action(service, action, **arguments)
        except FritzAuthorizationError as exc:
            raise DeviceAuthenticationError from exc
        except requests.RequestException as exc:
            raise DeviceUnreachableError(details={"reason": type(exc).__name__}) from exc

    # --- Eigenes Gerät ----------------------------------------------------
    def _read_own_device(self, connection: Any, address: IPAddress) -> DiscoveredDevice:
        info: Mapping[str, Any] = self._call(connection, "DeviceInfo1", "GetInfo")
        model = _clean(info.get("NewModelName")) or _clean(getattr(connection, "modelname", None))
        serial = _clean(info.get("NewSerialNumber"))
        mac = self._read_lan_mac(connection) or _mac_or_none(serial)
        return DiscoveredDevice(
            ip_address=address,
            mac=mac,
            model=model,
            friendly_name=_clean(info.get("NewDescription")),
            manufacturer=_clean(info.get("NewManufacturerName")) or "AVM",
            firmware_version=normalize_firmware_version(_clean(info.get("NewSoftwareVersion"))),
            hardware_version=_clean(info.get("NewHardwareVersion")),
            serial_number=serial,
            device_type=classify_device_type(model),
            tr064_available=True,
            sources=frozenset({DiscoverySource.TR064}),
        )

    def _read_lan_mac(self, connection: Any) -> MacAddress | None:
        try:
            result = self._call(connection, "LANEthernetInterfaceConfig1", "GetInfo")
        except (FritzConnectionException, DeviceUnreachableError) as exc:
            logger.debug("LAN-MAC nicht lesbar: %r", exc)
            return None
        return _mac_or_none(_clean(result.get("NewMACAddress")))

    # --- Mesh -------------------------------------------------------------
    def _read_mesh(self, connection: Any) -> list[DiscoveredDevice]:
        hosts = self._hosts_factory(fc=connection)
        try:
            topology = hosts.get_mesh_topology()
        except FritzAuthorizationError as exc:
            raise DeviceAuthenticationError from exc
        except (FritzConnectionException, requests.RequestException, ValueError) as exc:
            logger.info("Mesh-Liste nicht verfügbar (kein Mesh oder kein Master): %r", exc)
            return []
        try:
            nodes = parse_mesh_nodes(topology)
        except ValidationError as exc:
            logger.warning("Mesh-Liste unerwartet aufgebaut: %s", exc)
            return []
        return [self._with_ip(hosts, node) for node in nodes]

    def _with_ip(self, hosts: Any, node: DiscoveredDevice) -> DiscoveredDevice:
        if node.mac is None:  # pragma: no cover - parse_mesh_nodes garantiert MAC
            return node
        try:
            entry = hosts.get_specific_host_entry(node.mac.value)
            ip = parse_lan_address(str(entry.get("NewIPAddress", "")))
        except (FritzConnectionException, requests.RequestException, ValidationError) as exc:
            logger.debug("Keine IP für Mesh-Knoten %s: %r", node.mac, exc)
            return node
        return replace(node, ip_address=ip)


def combine_own_and_mesh(
    own: DiscoveredDevice, mesh: list[DiscoveredDevice]
) -> list[DiscoveredDevice]:
    """Führt das angesprochene Gerät mit seinem Eintrag in der Mesh-Liste zusammen.

    Das eigene Gerät steht an erster Stelle; TR-064-Werte (z. B. die IP, über die es
    angesprochen wurde) haben Vorrang vor der Mesh-Liste, die Mesh-Rolle kommt aus der Liste.
    """
    others: list[DiscoveredDevice] = []
    merged_own = own
    for node in mesh:
        if own.mac is not None and node.mac == own.mac:
            merged_own = node.merge(own)
        else:
            others.append(node)
    return [merged_own, *others]


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _mac_or_none(value: str | None) -> MacAddress | None:
    if not value:
        return None
    try:
        return MacAddress.parse(value)
    except ValidationError:
        return None
