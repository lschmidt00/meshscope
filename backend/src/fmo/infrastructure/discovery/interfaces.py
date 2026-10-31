"""Ermittlung der Netzwerkschnittstellen des Analyse-PCs über ``psutil``.

Ersetzt das archivierte Paket ``netifaces`` (siehe docs/01-systemplanung.md, A-2).
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from collections.abc import Mapping, Sequence
from typing import Any, Final

import psutil

from fmo.core.errors import ValidationError
from fmo.domain.models import MacAddress, NetworkInterface

logger = logging.getLogger(__name__)

# Virtuelle Adapter (Hypervisor, Container, VPN), auf denen keine FRITZ!Box zu erwarten ist.
VIRTUAL_INTERFACE_PATTERN: Final = re.compile(
    r"(vethernet|virtualbox|vmware|vmnet|hyper-v|docker|^br-|^veth|^virbr|wsl|tailscale|"
    r"zerotier|wireguard|^wg\d|^tun|^tap|^utun|loopback|npcap|^lo$|^lo\d)",
    re.IGNORECASE,
)

_DEFAULT_PREFIX = 24


class PsutilInterfaceEnumerator:
    """Implementiert ``NetworkInterfacePort``."""

    def list_ipv4_interfaces(self) -> list[NetworkInterface]:
        return interfaces_from_psutil(psutil.net_if_addrs(), psutil.net_if_stats())


def interfaces_from_psutil(
    addrs: Mapping[str, Sequence[Any]], stats: Mapping[str, Any]
) -> list[NetworkInterface]:
    """Wandelt die Rohdaten von psutil in gefilterte ``NetworkInterface``-Objekte um."""
    result: list[NetworkInterface] = []
    for name, entries in addrs.items():
        stat = stats.get(name)
        if stat is not None and not stat.isup:
            continue
        if VIRTUAL_INTERFACE_PATTERN.search(name):
            logger.debug("Überspringe virtuelle Schnittstelle %s", name)
            continue
        mac = _mac_of(entries)
        for entry in entries:
            if entry.family != socket.AF_INET:
                continue
            interface = _to_interface(name, entry.address, entry.netmask, mac)
            if interface is not None:
                result.append(interface)
    return sorted(result, key=lambda i: (i.name, int(i.address)))


def _to_interface(
    name: str, address: str, netmask: str | None, mac: MacAddress | None
) -> NetworkInterface | None:
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return None
    if ip.is_loopback or ip.is_link_local or not ip.is_private:
        return None
    try:
        network = ipaddress.IPv4Network(f"{ip}/{netmask or _DEFAULT_PREFIX}", strict=False)
    except ValueError:
        network = ipaddress.IPv4Network(f"{ip}/{_DEFAULT_PREFIX}", strict=False)
    return NetworkInterface(name=name, address=ip, network=network, mac=mac)


def _mac_of(entries: Sequence[Any]) -> MacAddress | None:
    for entry in entries:
        if entry.family == psutil.AF_LINK and entry.address:
            try:
                return MacAddress.parse(entry.address)
            except ValidationError:
                return None
    return None
