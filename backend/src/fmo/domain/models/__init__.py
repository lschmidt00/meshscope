"""Framework-freie Domänenmodelle (Entitäten, Value Objects, Aufzählungen)."""

from fmo.domain.models.device import DeviceType, MeshRole
from fmo.domain.models.discovery import (
    Credentials,
    DeviceDescription,
    DiscoveredDevice,
    DiscoverySource,
    NetworkInterface,
    parse_lan_address,
)
from fmo.domain.models.mac import MacAddress
from fmo.domain.models.measurement import MeasurementResolution, MeasurementSubject

__all__ = [
    "Credentials",
    "DeviceDescription",
    "DeviceType",
    "DiscoveredDevice",
    "DiscoverySource",
    "MacAddress",
    "MeasurementResolution",
    "MeasurementSubject",
    "MeshRole",
    "NetworkInterface",
    "parse_lan_address",
]
