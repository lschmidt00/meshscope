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
from fmo.application.ports.topology import TopologyReading
from fmo.core.errors import DeviceAuthenticationError, DeviceUnreachableError, ValidationError
from fmo.domain.discovery.classification import classify_device_type, normalize_firmware_version
from fmo.domain.models import (
    Credentials,
    DiscoveredDevice,
    DiscoverySource,
    MacAddress,
    MeshObservation,
    ObservedNode,
    parse_lan_address,
)
from fmo.infrastructure.fritz.meshlist import (
    node_mac_aliases,
    parse_mesh_nodes,
    parse_mesh_observation,
)

logger = logging.getLogger(__name__)

ConnectionFactory = Callable[..., Any]

# Lesende Aktionen, die dieser Adapter direkt oder über FritzHosts auslöst (Dokumentation und
# Schutz für direkte Aufrufe über ``_call``).
_READ_ONLY_ACTIONS: Final = frozenset(
    {
        ("DeviceInfo1", "GetInfo"),
        ("LANEthernetInterfaceConfig1", "GetInfo"),
        ("Hosts1", "X_AVM-DE_GetMeshListPath"),
        ("Hosts1", "GetSpecificHostEntry"),
        ("Hosts1", "X_AVM-DE_GetHostListPath"),
    }
)


class FritzConnectionInspector:
    """Implementiert ``Tr064InspectorPort`` und ``MeshTopologyPort``."""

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
    def _fetch_mesh_list(self, connection: Any) -> tuple[Any, dict[str, Any] | None]:
        """Lädt die Mesh-Liste; ``None``, wenn das Gerät keine liefert (kein Mesh/kein Master)."""
        hosts = self._hosts_factory(fc=connection)
        try:
            topology = hosts.get_mesh_topology()
        except FritzAuthorizationError as exc:
            raise DeviceAuthenticationError from exc
        except (FritzConnectionException, requests.RequestException, ValueError) as exc:
            logger.info("Mesh-Liste nicht verfügbar (kein Mesh oder kein Master): %r", exc)
            return hosts, None
        if not isinstance(topology, dict):
            logger.warning("Mesh-Liste hat ein unerwartetes Format: %s", type(topology).__name__)
            return hosts, None
        return hosts, topology

    def _read_mesh(self, connection: Any) -> list[DiscoveredDevice]:
        hosts, topology = self._fetch_mesh_list(connection)
        if topology is None:
            return []
        try:
            nodes = parse_mesh_nodes(topology)
        except ValidationError as exc:
            logger.warning("Mesh-Liste unerwartet aufgebaut: %s", exc)
            return []
        aliases = node_mac_aliases(topology)
        host_table = self._read_host_table(hosts)
        return [self._with_ip(hosts, node, aliases, host_table) for node in nodes]

    # --- Topologie (implementiert MeshTopologyPort) --------------------------
    def read_topology(self, address: IPAddress, credentials: Credentials) -> TopologyReading:
        connection = self._connect(address, credentials)
        own = self._read_own_device(connection, address)
        hosts, topology = self._fetch_mesh_list(connection)
        if topology is not None:
            try:
                host_table = self._read_host_table(hosts)
                if own.mac is not None:
                    # Die FRITZ!Box steht nicht in ihrer eigenen Host-Tabelle.
                    host_table[own.mac] = address
                observation = parse_mesh_observation(topology, ip_by_mac=host_table)
                own = _complete_own(own, topology)
                return TopologyReading(observation=observation, device=own, mesh_available=True)
            except ValidationError as exc:
                logger.warning("Mesh-Liste unerwartet aufgebaut: %s", exc)
        return TopologyReading(
            observation=MeshObservation(nodes=(_observed_from_device(own),), links=()),
            device=own,
            mesh_available=False,
        )

    def read_raw_mesh_list(self, address: IPAddress, credentials: Credentials) -> dict[str, Any]:
        connection = self._connect(address, credentials)
        _, topology = self._fetch_mesh_list(connection)
        if topology is None:
            raise DeviceUnreachableError(
                "Das Gerät liefert keine Mesh-Liste (kein Mesh Master oder fehlende Berechtigung).",
                details={"address": str(address)},
            )
        return topology

    def _read_host_table(self, hosts: Any) -> dict[MacAddress, IPAddress]:
        """Lädt die Host-Tabelle der FRITZ!Box in einem Aufruf (MAC → IP)."""
        try:
            entries = hosts.get_hosts_attributes()
        except (FritzConnectionException, requests.RequestException, ValueError) as exc:
            logger.info("Host-Tabelle nicht verfügbar: %r", exc)
            return {}
        return host_table_from_attributes(entries)

    def _with_ip(
        self,
        hosts: Any,
        node: DiscoveredDevice,
        aliases: Mapping[MacAddress, frozenset[MacAddress]],
        host_table: Mapping[MacAddress, IPAddress],
    ) -> DiscoveredDevice:
        if node.mac is None:  # pragma: no cover - parse_mesh_nodes garantiert MAC
            return node
        candidates = [node.mac, *sorted(aliases.get(node.mac, frozenset()) - {node.mac}, key=str)]
        for mac in candidates:
            if mac in host_table:
                return replace(node, ip_address=host_table[mac])
        for mac in candidates:
            ip = self._lookup_single_host(hosts, mac)
            if ip is not None:
                return replace(node, ip_address=ip)
        logger.debug("Keine IP für Mesh-Knoten %s gefunden", node.mac)
        return node

    def _lookup_single_host(self, hosts: Any, mac: MacAddress) -> IPAddress | None:
        try:
            entry = hosts.get_specific_host_entry(mac.value)
            return parse_lan_address(str(entry.get("NewIPAddress", "")))
        except (FritzConnectionException, requests.RequestException, ValidationError) as exc:
            logger.debug("GetSpecificHostEntry für %s ohne Ergebnis: %r", mac, exc)
            return None


def host_table_from_attributes(entries: Any) -> dict[MacAddress, IPAddress]:
    """Wandelt ``FritzHosts.get_hosts_attributes()`` in eine MAC→IP-Tabelle um.

    Bei mehreren Einträgen pro MAC gewinnt ein aktiver Host.
    """
    table: dict[MacAddress, IPAddress] = {}
    active: set[MacAddress] = set()
    if not isinstance(entries, list):
        return table
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        mac = _mac_or_none(_clean(entry.get("MACAddress")))
        raw_ip = _clean(entry.get("IPAddress"))
        if mac is None or raw_ip is None:
            continue
        try:
            ip = parse_lan_address(raw_ip)
        except ValidationError:
            continue
        is_active = str(entry.get("Active", "")).strip() in {"1", "true", "True"}
        if mac not in table or (is_active and mac not in active):
            table[mac] = ip
        if is_active:
            active.add(mac)
    return table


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


def _complete_own(own: DiscoveredDevice, topology: dict[str, Any]) -> DiscoveredDevice:
    """Ergänzt das eigene Gerät um die Mesh-Rolle aus der Mesh-Liste."""
    try:
        nodes = parse_mesh_nodes(topology)
    except ValidationError:
        return own
    return combine_own_and_mesh(own, nodes)[0]


def _observed_from_device(device: DiscoveredDevice) -> ObservedNode:
    """Einzelknoten, wenn keine Mesh-Liste verfügbar ist."""
    return ObservedNode(
        uid=f"device:{device.mac or device.ip_address}",
        mac=device.mac,
        name=device.friendly_name,
        model=device.model,
        manufacturer=device.manufacturer,
        firmware_version=device.firmware_version,
        mesh_role=device.mesh_role,
        is_meshed=False,
        ip_address=device.ip_address,
    )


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
