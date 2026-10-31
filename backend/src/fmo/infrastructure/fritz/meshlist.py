"""Auswertung der AVM-Mesh-Liste (JSON über ``Hosts1:X_AVM-DE_GetMeshListPath``).

Die Mesh-Liste enthält alle Knoten des Heimnetzes – AVM-Infrastruktur und Clients. In
Phase 3 werden nur AVM-Geräte übernommen; Verbindungen (``node_links``) wertet Phase 4 aus.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fmo.core.errors import ValidationError
from fmo.domain.discovery.classification import (
    classify_device_type,
    is_avm_device,
    mesh_role_from_mesh_list,
    normalize_firmware_version,
)
from fmo.domain.models import DiscoveredDevice, DiscoverySource, MacAddress

logger = logging.getLogger(__name__)


def _str(node: Mapping[str, Any], key: str) -> str | None:
    value = node.get(key)
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def parse_mesh_nodes(topology: Mapping[str, Any]) -> list[DiscoveredDevice]:
    """Extrahiert alle AVM-Knoten aus der Mesh-Liste. Unbrauchbare Knoten werden übersprungen."""
    nodes = topology.get("nodes")
    if not isinstance(nodes, list):
        msg = "Mesh-Liste enthält kein Feld 'nodes'."
        raise ValidationError(msg)
    devices: list[DiscoveredDevice] = []
    for node in nodes:
        if not isinstance(node, Mapping):
            continue
        model = _str(node, "device_model")
        manufacturer = _str(node, "device_manufacturer")
        if not is_avm_device(manufacturer, model):
            continue
        raw_mac = _str(node, "device_mac_address")
        try:
            mac = MacAddress.parse(raw_mac) if raw_mac else None
        except ValidationError:
            logger.debug("Ungültige MAC in Mesh-Liste: %r", raw_mac)
            mac = None
        if mac is None:
            continue
        devices.append(
            DiscoveredDevice(
                ip_address=None,
                mac=mac,
                model=model,
                friendly_name=_str(node, "device_name"),
                manufacturer=manufacturer or "AVM",
                firmware_version=normalize_firmware_version(_str(node, "device_firmware_version")),
                device_type=classify_device_type(model, _str(node, "device_name")),
                mesh_role=mesh_role_from_mesh_list(
                    _str(node, "mesh_role"), is_meshed=bool(node.get("is_meshed", False))
                ),
                sources=frozenset({DiscoverySource.MESH_LIST}),
            )
        )
    return devices


def node_mac_aliases(topology: Mapping[str, Any]) -> dict[MacAddress, frozenset[MacAddress]]:
    """Ordnet jeder Geräte-MAC alle MACs ihrer Schnittstellen zu.

    Repeater erscheinen in der Host-Tabelle der FRITZ!Box oft nicht unter der Geräte-MAC
    (``device_mac_address``), sondern unter der MAC ihrer WLAN-/Uplink-Schnittstelle. Für die
    IP-Zuordnung werden daher alle bekannten MACs eines Knotens herangezogen.
    """
    aliases: dict[MacAddress, frozenset[MacAddress]] = {}
    nodes = topology.get("nodes")
    if not isinstance(nodes, list):
        return aliases
    for node in nodes:
        if not isinstance(node, Mapping):
            continue
        primary = _parse_mac(_str(node, "device_mac_address"))
        if primary is None:
            continue
        macs = {primary}
        interfaces = node.get("node_interfaces")
        if isinstance(interfaces, list):
            for interface in interfaces:
                if isinstance(interface, Mapping):
                    mac = _parse_mac(_str(interface, "mac_address"))
                    if mac is not None:
                        macs.add(mac)
        aliases[primary] = frozenset(macs)
    return aliases


def _parse_mac(raw: str | None) -> MacAddress | None:
    if not raw:
        return None
    try:
        mac = MacAddress.parse(raw)
    except ValidationError:
        return None
    return None if mac.value == "00:00:00:00:00:00" else mac
