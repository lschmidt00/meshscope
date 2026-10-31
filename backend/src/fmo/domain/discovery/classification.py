"""Klassifikation von AVM-Geräten anhand ihrer Beschreibungen.

Alle Funktionen sind rein (keine I/O) und daher vollständig unit-testbar.
"""

from __future__ import annotations

import re
from typing import Final

from fmo.core.errors import ValidationError
from fmo.domain.models import DeviceType, MacAddress, MeshRole

AVM_MANUFACTURER_PATTERN: Final = re.compile(r"\bAVM\b", re.IGNORECASE)
_UDN_MAC_SUFFIX: Final = re.compile(r"([0-9A-Fa-f]{12})\s*$")


def is_avm_device(manufacturer: str | None, model: str | None) -> bool:
    """True, wenn Hersteller oder Modellname auf ein AVM-Gerät hinweisen."""
    if manufacturer and AVM_MANUFACTURER_PATTERN.search(manufacturer):
        return True
    return bool(model and model.strip().upper().startswith("FRITZ!"))


def classify_device_type(model: str | None, friendly_name: str | None = None) -> DeviceType:
    """Leitet die Geräteklasse aus Modell- bzw. Anzeigenamen ab.

    Beispiele: „FRITZ!Box 7590 AX“ → Router, „FRITZ!Repeater 6000“ → Repeater,
    „FRITZ!Powerline 1260E“ → Powerline. Reihenfolge ist relevant: Powerline-Adapter mit
    WLAN heißen teils „FRITZ!Powerline 1260 WLAN Set“ und dürfen nicht als Repeater gelten.
    """
    for text in (model, friendly_name):
        if not text:
            continue
        lowered = text.lower()
        if "powerline" in lowered:
            return DeviceType.POWERLINE
        if "repeater" in lowered:
            return DeviceType.REPEATER
        if "fritz!box" in lowered:
            return DeviceType.ROUTER
    return DeviceType.UNKNOWN


def mesh_role_from_mesh_list(raw_role: str | None, *, is_meshed: bool) -> MeshRole:
    """Übersetzt die Rollenangabe der AVM-Mesh-Liste.

    AVM verwendet ``master`` und ``slave``; Geräte außerhalb des Mesh erscheinen mit
    ``is_meshed = false`` (Rolle oft ``unknown``).
    """
    role = (raw_role or "").strip().lower()
    if role == "master":
        return MeshRole.MASTER
    if not is_meshed:
        return MeshRole.NONE
    if role in {"slave", "client", "repeater"}:
        return MeshRole.REPEATER
    return MeshRole.UNKNOWN


def mac_from_udn(udn: str | None) -> MacAddress | None:
    """Extrahiert die MAC-Adresse aus einer AVM-UDN.

    AVM-Geräte bilden die letzten 12 Hex-Zeichen ihrer UDN aus der LAN-MAC, z. B.
    ``uuid:75802409-bccb-40e7-8e6c-3CA62F0102AB`` → ``3C:A6:2F:01:02:AB``. Da das eine
    Herstellerkonvention ist, wird das Ergebnis nur als Fallback verwendet.
    """
    if not udn:
        return None
    match = _UDN_MAC_SUFFIX.search(udn)
    if match is None:
        return None
    try:
        mac = MacAddress.parse(match.group(1))
    except ValidationError:  # pragma: no cover - Regex garantiert gültiges Format
        return None
    if mac.is_multicast or mac.value == "00:00:00:00:00:00":
        return None
    return mac


_FIRMWARE_PATTERN: Final = re.compile(r"^\s*(\d+)\.(\d{1,2})\.(\d{1,2})")


def normalize_firmware_version(raw: str | None) -> str | None:
    """Normalisiert FRITZ!OS-Versionen auf die vom Nutzer bekannte Form ``Major.Minor``.

    TR-064 liefert ``<Produktcode>.<Major>.<Minor>``, z. B. ``154.07.57`` → ``7.57``.
    Bereits normalisierte Werte (``7.57``) bleiben unverändert.
    """
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    match = _FIRMWARE_PATTERN.match(value)
    if match:
        return f"{int(match.group(2))}.{match.group(3)}"
    return value
