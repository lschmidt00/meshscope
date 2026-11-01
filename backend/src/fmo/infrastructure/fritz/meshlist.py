"""Auswertung der AVM-Mesh-Liste (JSON über ``Hosts1:X_AVM-DE_GetMeshListPath``).

Die Mesh-Liste enthält alle Knoten des Heimnetzes – AVM-Infrastruktur und Clients – mit
ihren Schnittstellen (``node_interfaces``) und Verbindungen (``node_links``).

* ``parse_mesh_nodes``: nur AVM-Geräte (Geräteinventar, Phase 3)
* ``parse_mesh_observation``: alle Knoten und Verbindungen (Topologie, Phase 4)

Das Format ist von AVM nicht öffentlich spezifiziert; alle Felder werden defensiv gelesen.
Verifiziert an einem realen Export (FRITZ!OS 8.25, ``schema_version`` 8.7):

* Datenraten in kbit/s; ``rx``/``tx`` aus Sicht von ``node_1``.
* ``rx_rcpi``/``tx_rcpi`` sind bereits dBm (gemessen an ``node_1`` bzw. ``node_2``); 255 = fehlt.
* Repeater-Uplinks (``opmode = REPEATER``) tragen AVMs Standortbewertung ``client_position``.
* Knoten führen ihre IP-Adressen in ``ip_addresses`` (mit Präfixlänge und Attributen).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

from fmo.core.errors import ValidationError
from fmo.domain.discovery.classification import (
    classify_device_type,
    is_avm_device,
    mesh_role_from_mesh_list,
    normalize_firmware_version,
)
from fmo.domain.models import (
    DiscoveredDevice,
    DiscoverySource,
    MacAddress,
    Medium,
    MeshObservation,
    ObservedInterface,
    ObservedLink,
    ObservedNode,
    PlacementHint,
    WifiBand,
    parse_lan_address,
)
from fmo.domain.models.topology import IPAddress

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


# --------------------------------------------------------------------------- Topologie
_RCPI_MAX_VALID = 220  # IEEE 802.11 RCPI: 0…220 gültig, 255 = nicht verfügbar
_KBIT_PER_MBIT = 1000


def medium_from_type(raw: str | None) -> Medium:
    value = (raw or "").strip().upper()
    if value in {"LAN", "ETHERNET"}:
        return Medium.LAN
    if value in {"WLAN", "WIFI"}:
        return Medium.WLAN
    if value in {"PLC", "POWERLINE"}:
        return Medium.PLC
    return Medium.UNKNOWN


_BAND_IN_NAME = re.compile(r"(?<![0-9])(2|5|6)G", re.IGNORECASE)


def band_from_interface(name: str | None, channel: Any = None) -> WifiBand | None:
    """Ermittelt das Funkband aus dem Schnittstellennamen (z. B. ``AP:5G:0``) oder dem Kanal."""
    if name:
        match = _BAND_IN_NAME.search(name)
        if match:
            return {"2": WifiBand.GHZ_2_4, "5": WifiBand.GHZ_5, "6": WifiBand.GHZ_6}[match.group(1)]
    if isinstance(channel, int) and not isinstance(channel, bool) and channel > 0:
        return WifiBand.GHZ_2_4 if channel <= 14 else WifiBand.GHZ_5  # noqa: PLR2004
    return None


def rate_mbps(raw: Any) -> float | None:
    """AVM liefert Datenraten in kbit/s."""
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw < 0:
        return None
    return round(raw / _KBIT_PER_MBIT, 3)


def signal_dbm_from_rcpi(raw: Any) -> int | None:
    """Liest die Signalstärke aus ``rx_rcpi``/``tx_rcpi``.

    FRITZ!OS 8.x liefert negative dBm-Werte direkt (z. B. ``-60``); ``255`` bedeutet „nicht
    verfügbar“. Positive Werte 0…220 werden vorsorglich als RCPI nach IEEE 802.11k
    interpretiert (``dBm = RCPI / 2 − 110``).
    """
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    if raw < 0:
        return round(raw) if raw >= -120 else None  # noqa: PLR2004
    if raw > _RCPI_MAX_VALID:
        return None
    return round(raw / 2 - 110)


_PLACEMENT = {
    "ok": PlacementHint.OK,
    "too_far": PlacementHint.TOO_FAR,
    "too_close": PlacementHint.TOO_CLOSE,
}
_WIDTH = re.compile(r"(\d+)\s*MHz", re.IGNORECASE)


def placement_hint(raw: Any) -> PlacementHint | None:
    return _PLACEMENT.get(raw.strip().lower()) if isinstance(raw, str) else None


def _int(raw: Any) -> int | None:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


def channel_width_mhz(info: Any) -> int | None:
    if not isinstance(info, Mapping):
        return None
    raw = info.get("channel_width")
    match = _WIDTH.search(raw) if isinstance(raw, str) else None
    return int(match.group(1)) if match else None


def node_ipv4(raw_node: Mapping[str, Any]) -> IPAddress | None:
    """Bevorzugte IPv4-Adresse aus ``ip_addresses`` (ohne Link-Local und Gastnetz)."""
    best: tuple[int, IPAddress] | None = None
    for entry in _list(raw_node.get("ip_addresses")):
        value = entry.get("value")
        if entry.get("version") != "V4" or not isinstance(value, str):
            continue
        attributes = {str(a).upper() for a in entry.get("attributes") or [] if isinstance(a, str)}
        if attributes & {"LINK_LOCAL", "AUTO_IP", "GUEST"}:
            continue
        try:
            address = parse_lan_address(value.split("/", 1)[0])
        except ValidationError:
            continue
        rank = 0 if "MANAGEMENT" in attributes else 1
        if best is None or rank < best[0]:
            best = (rank, address)
    return best[1] if best else None


def parse_mesh_observation(
    topology: Mapping[str, Any],
    *,
    ip_by_mac: Mapping[MacAddress, IPAddress] | None = None,
) -> MeshObservation:
    """Übersetzt die AVM-Mesh-Liste in eine neutrale ``MeshObservation``."""
    raw_nodes = topology.get("nodes")
    if not isinstance(raw_nodes, list):
        msg = "Mesh-Liste enthält kein Feld 'nodes'."
        raise ValidationError(msg)
    ips = ip_by_mac or {}

    interfaces_by_uid: dict[str, ObservedInterface] = {}
    nodes: list[ObservedNode] = []
    raw_links: list[Mapping[str, Any]] = []
    for raw in raw_nodes:
        if not isinstance(raw, Mapping):
            continue
        uid = _str(raw, "uid")
        if uid is None:
            continue
        interfaces: list[ObservedInterface] = []
        for raw_interface in _list(raw.get("node_interfaces")):
            interface = _parse_interface(raw_interface)
            if interface is None:
                continue
            interfaces.append(interface)
            interfaces_by_uid[interface.uid] = interface
            raw_links.extend(_list(raw_interface.get("node_links")))
        mac = _parse_mac(_str(raw, "device_mac_address"))
        all_macs = [m for m in (mac, *(i.mac for i in interfaces)) if m is not None]
        nodes.append(
            ObservedNode(
                uid=uid,
                mac=mac,
                name=_str(raw, "device_name"),
                model=_str(raw, "device_model"),
                manufacturer=_str(raw, "device_manufacturer"),
                firmware_version=normalize_firmware_version(_str(raw, "device_firmware_version")),
                mesh_role=mesh_role_from_mesh_list(
                    _str(raw, "mesh_role"), is_meshed=bool(raw.get("is_meshed", False))
                ),
                is_meshed=bool(raw.get("is_meshed", False)),
                ip_address=node_ipv4(raw) or next((ips[m] for m in all_macs if m in ips), None),
                interfaces=tuple(interfaces),
            )
        )
    links = [
        link
        for raw_link in raw_links
        if (link := _parse_link(raw_link, interfaces_by_uid)) is not None
    ]
    return MeshObservation(nodes=tuple(nodes), links=tuple(links))


def _list(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _parse_interface(raw: Mapping[str, Any]) -> ObservedInterface | None:
    uid = _str(raw, "uid")
    if uid is None:
        return None
    name = _str(raw, "name") or ""
    medium = medium_from_type(_str(raw, "type"))
    is_wlan = medium is Medium.WLAN
    return ObservedInterface(
        uid=uid,
        name=name,
        medium=medium,
        mac=_parse_mac(_str(raw, "mac_address")),
        band=band_from_interface(name, raw.get("current_channel")) if is_wlan else None,
        opmode=_str(raw, "opmode") if is_wlan else None,
        channel=_int(raw.get("current_channel")) if is_wlan else None,
        channel_width_mhz=channel_width_mhz(raw.get("current_channel_info")) if is_wlan else None,
        channel_utilization=_int(raw.get("channel_utilization")) if is_wlan else None,
        placement_hint=placement_hint(raw.get("client_position")) if is_wlan else None,
        noise_dbm=signal_dbm_from_rcpi(raw.get("anpi")) if is_wlan else None,
        phymodes=tuple(
            str(mode).lower() for mode in raw.get("phymodes") or [] if isinstance(mode, str)
        )
        if is_wlan
        else (),
    )


def _parse_link(
    raw: Mapping[str, Any], interfaces: Mapping[str, ObservedInterface]
) -> ObservedLink | None:
    node_1, node_2 = _str(raw, "node_1_uid"), _str(raw, "node_2_uid")
    if node_1 is None or node_2 is None:
        return None
    interface_1_uid = _str(raw, "node_interface_1_uid")
    interface_2_uid = _str(raw, "node_interface_2_uid")
    ends = [interfaces.get(uid) for uid in (interface_1_uid, interface_2_uid) if uid]
    medium = medium_from_type(_str(raw, "type"))
    if medium is Medium.UNKNOWN:
        medium = next((i.medium for i in ends if i and i.medium is not Medium.UNKNOWN), medium)
    is_wlan = medium is Medium.WLAN
    band = next((i.band for i in ends if i and i.band), None) if is_wlan else None
    hint = next((i.placement_hint for i in ends if i and i.placement_hint), None)
    state = (_str(raw, "state") or "CONNECTED").upper()
    return ObservedLink(
        uid=_str(raw, "uid") or "",
        node_1_uid=node_1,
        node_2_uid=node_2,
        medium=medium,
        connected=state == "CONNECTED",
        band=band,
        interface_1_uid=interface_1_uid,
        interface_2_uid=interface_2_uid,
        cur_rate_rx_mbps=rate_mbps(raw.get("cur_data_rate_rx")),
        cur_rate_tx_mbps=rate_mbps(raw.get("cur_data_rate_tx")),
        max_rate_rx_mbps=rate_mbps(raw.get("max_data_rate_rx")),
        max_rate_tx_mbps=rate_mbps(raw.get("max_data_rate_tx")),
        signal_1_dbm=signal_dbm_from_rcpi(raw.get("rx_rcpi")) if is_wlan else None,
        signal_2_dbm=signal_dbm_from_rcpi(raw.get("tx_rcpi")) if is_wlan else None,
        placement_hint=hint,
        availability_pct=_availability(raw),
    )


def _availability(raw: Mapping[str, Any]) -> int | None:
    values = [
        value
        for key in ("cur_availability_rx", "cur_availability_tx")
        if (value := _int(raw.get(key))) is not None and 0 <= value <= 100  # noqa: PLR2004
    ]
    return min(values) if values else None
