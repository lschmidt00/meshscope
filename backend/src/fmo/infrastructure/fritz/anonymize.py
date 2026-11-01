"""Anonymisierung von Mesh-Listen für Diagnose-Exporte.

Ziel: Struktur, Modelle, Firmware, Schnittstellentypen und Messwerte bleiben erhalten;
alles, was ein Gerät oder eine Person identifiziert, wird konsistent ersetzt:

* MAC-Adressen → gleicher Herstellerteil (OUI), laufende Nummer im Geräteteil
  (``60:B5:8D:D2:DD:5A`` → ``60:B5:8D:00:00:01``). Gleiche MAC → gleicher Ersatz.
* IP-Adressen (auch mit Präfix, z. B. ``192.168.178.1/24``) → ``192.168.178.<n>`` bzw.
  ``fd00::<n>``. Das ist wichtig, weil IPv6-Adressen das öffentliche Präfix des Anschlusses
  und – bei EUI-64 – die echte MAC-Adresse enthalten.
* Gerätenamen → Modellname (AVM-Geräte) bzw. ``client-<n>``
* SSIDs, LLDP-Namen, DHCP-Herstellerkennungen und sonstige Namensfelder → Platzhalter
"""

from __future__ import annotations

import copy
import ipaddress
import re
from collections.abc import Callable
from typing import Any, Final

_MAC: Final = re.compile(
    r"(?i)\b([0-9a-f]{2})[:-]([0-9a-f]{2})[:-]([0-9a-f]{2})[:-][0-9a-f]{2}[:-][0-9a-f]{2}[:-][0-9a-f]{2}\b"
)
_NAME_KEYS: Final = frozenset(
    {
        "device_name_lldp",
        "device_friendly_name",
        "device_vendor_class_id",
        "hostname",
        "host_name",
        "friendly_name",
        "user_name",
        "username",
    }
)
_SSID_KEYS: Final = frozenset({"ssid", "ssid_2g", "ssid_5g", "ssid_6g"})
_INTERFACE_NAME: Final = re.compile(r"^[A-Z0-9]+(:[A-Z0-9]+)*$")


class MeshListAnonymizer:
    def __init__(self) -> None:
        self._macs: dict[str, str] = {}
        self._ips: dict[str, str] = {}
        self._ssids: dict[str, str] = {}
        self._names: dict[str, str] = {}
        self._clients = 0

    def anonymize(self, data: dict[str, Any]) -> dict[str, Any]:
        result = copy.deepcopy(data)
        nodes = result.get("nodes")
        if isinstance(nodes, list):
            for node in nodes:
                if isinstance(node, dict):
                    self._anonymize_node_name(node)
        anonymized = self._walk(result)
        assert isinstance(anonymized, dict)  # noqa: S101 - Struktur bleibt erhalten
        return anonymized

    def _anonymize_node_name(self, node: dict[str, Any]) -> None:
        model = node.get("device_model")
        manufacturer = str(node.get("device_manufacturer") or "")
        if (isinstance(model, str) and model.upper().startswith("FRITZ!")) or "AVM" in manufacturer:
            node["device_name"] = model or "AVM-Gerät"
        else:
            self._clients += 1
            node["device_name"] = f"client-{self._clients}"

    def _walk(self, value: Any, key: str | None = None) -> Any:
        if isinstance(value, dict):
            return {k: self._walk(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self._walk(item, key) for item in value]
        if isinstance(value, str):
            return self._anonymize_string(value, key)
        return value

    def _anonymize_string(self, value: str, key: str | None) -> str:
        if key == "device_name":
            return value  # bereits in _anonymize_node_name ersetzt
        if key in _SSID_KEYS and value:
            return self._mapped(self._ssids, value, lambda n: f"SSID-{n}")
        if key in _NAME_KEYS and value:
            return self._mapped(self._names, value, lambda n: f"name-{n}")
        if key == "name" and value and not _INTERFACE_NAME.match(value):
            return "name"
        interface = _as_ip_interface(value)
        if interface is not None:
            ip = interface.ip
            fake = self._mapped(self._ips, str(ip), lambda n: _fake_ip(ip, n))
            return f"{fake}/{interface.network.prefixlen}" if "/" in value else fake
        return _MAC.sub(self._fake_mac, value)

    def _fake_mac(self, match: re.Match[str]) -> str:
        original = match.group(0).upper().replace("-", ":")
        oui = ":".join(group.upper() for group in match.groups())

        def build(n: int) -> str:
            return f"{oui}:{(n >> 16) & 0xFF:02X}:{(n >> 8) & 0xFF:02X}:{n & 0xFF:02X}"

        return self._mapped(self._macs, original, build)

    @staticmethod
    def _mapped(table: dict[str, str], original: str, factory: Callable[[int], str]) -> str:
        if original not in table:
            table[original] = factory(len(table) + 1)
        return table[original]


def _as_ip_interface(value: str) -> ipaddress.IPv4Interface | ipaddress.IPv6Interface | None:
    """Erkennt IP-Adressen mit oder ohne Präfixlänge (``192.168.178.1/24``, ``fe80::1/64``)."""
    candidate = value.strip()
    if not candidate or len(candidate) > 50 or not (candidate[0].isdigit() or ":" in candidate):  # noqa: PLR2004
        return None
    if candidate.count("/") > 1:
        return None
    try:
        return ipaddress.ip_interface(candidate)
    except ValueError:
        return None


def _fake_ip(original: ipaddress.IPv4Address | ipaddress.IPv6Address, n: int) -> str:
    if isinstance(original, ipaddress.IPv4Address):
        return f"192.168.178.{n % 254 + 1}"
    return f"fd00::{n:x}"


def anonymize_mesh_list(data: dict[str, Any]) -> dict[str, Any]:
    return MeshListAnonymizer().anonymize(data)
