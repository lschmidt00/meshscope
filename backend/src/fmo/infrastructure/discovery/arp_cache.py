"""MAC-Ermittlung über den ARP-/Neighbor-Cache des Betriebssystems.

Nach SSDP-, HTTP- oder TCP-Kontakt kennt das Betriebssystem die MAC-Adresse des Geräts.
Das funktioniert ohne Administratorrechte und ohne Npcap.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

from fmo.application.ports.discovery import IPAddress
from fmo.core.errors import ValidationError
from fmo.domain.models import MacAddress

logger = logging.getLogger(__name__)

PROC_NET_ARP: Final = Path("/proc/net/arp")
_MAC_IN_TEXT: Final = re.compile(r"([0-9A-Fa-f]{1,2}(?:[:-][0-9A-Fa-f]{1,2}){5})")
_ARP_TIMEOUT_S: Final = 2.0


def _normalize_loose_mac(raw: str) -> MacAddress | None:
    """macOS gibt führende Nullen nicht aus (``0:1a:2b:…``)."""
    parts = re.split(r"[:-]", raw)
    try:
        mac = MacAddress.parse(":".join(part.zfill(2) for part in parts))
    except ValidationError:
        return None
    if mac.value in {"00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"}:
        return None
    return mac


def parse_proc_net_arp(content: str, address: IPAddress) -> MacAddress | None:
    """Parst ``/proc/net/arp`` (Linux)."""
    for line in content.splitlines()[1:]:
        columns = line.split()
        if len(columns) >= 4 and columns[0] == str(address):  # noqa: PLR2004
            return _normalize_loose_mac(columns[3])
    return None


def parse_arp_output(output: str, address: IPAddress) -> MacAddress | None:
    """Parst die Ausgabe von ``arp -a <ip>`` (Windows) bzw. ``arp -n <ip>`` (macOS)."""
    target = str(address)
    for line in output.splitlines():
        tokens = re.split(r"[\s()]+", line.strip())
        if target not in tokens:
            continue
        match = _MAC_IN_TEXT.search(line)
        if match:
            return _normalize_loose_mac(match.group(1))
    return None


class SystemMacLookup:
    """Implementiert ``MacLookupPort``."""

    def lookup(self, address: IPAddress) -> MacAddress | None:
        if isinstance(address, ipaddress.IPv6Address):
            return None
        try:
            if sys.platform.startswith("linux") and PROC_NET_ARP.exists():
                return parse_proc_net_arp(PROC_NET_ARP.read_text(encoding="ascii"), address)
            return self._lookup_via_arp_command(address)
        except (OSError, UnicodeDecodeError, subprocess.SubprocessError) as exc:
            logger.debug("ARP-Abfrage für %s fehlgeschlagen: %r", address, exc)
            return None

    def _lookup_via_arp_command(self, address: IPAddress) -> MacAddress | None:
        executable = shutil.which("arp")
        if executable is None:
            return None
        flag = "-a" if sys.platform == "win32" else "-n"
        completed = subprocess.run(  # noqa: S603 - fester Befehl, validierte IP, keine Shell
            [executable, flag, str(address)],
            capture_output=True,
            timeout=_ARP_TIMEOUT_S,
            check=False,
        )
        output = completed.stdout.decode("utf-8", errors="replace")
        return parse_arp_output(output, address)
