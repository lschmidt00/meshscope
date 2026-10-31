"""Aufzählungen rund um AVM-Infrastrukturgeräte."""

from __future__ import annotations

from enum import StrEnum


class DeviceType(StrEnum):
    """Physische Geräteklasse."""

    ROUTER = "router"
    """FRITZ!Box (DSL/Kabel/Glasfaser/LTE/5G oder als IP-Client betrieben)."""

    REPEATER = "repeater"
    """FRITZ!Repeater (WLAN- oder LAN-Brücke)."""

    POWERLINE = "powerline"
    """FRITZ!Powerline-Adapter (mit oder ohne WLAN)."""

    UNKNOWN = "unknown"


class MeshRole(StrEnum):
    """Rolle eines Geräts im FRITZ!-Mesh."""

    MASTER = "master"
    """Mesh Master: verwaltet das Mesh und verteilt die WLAN-Einstellungen."""

    REPEATER = "repeater"
    """Mesh Repeater: übernimmt Einstellungen vom Master (auch FRITZ!Box als Repeater)."""

    NONE = "none"
    """Gerät ist bekannt, aber nicht Teil des Mesh."""

    UNKNOWN = "unknown"
    """Rolle (noch) nicht ermittelbar, z. B. ohne Zugangsdaten."""
