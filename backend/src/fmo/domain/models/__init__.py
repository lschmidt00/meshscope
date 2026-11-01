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
from fmo.domain.models.topology import (
    Medium,
    MeshObservation,
    NodeKind,
    ObservedInterface,
    ObservedLink,
    ObservedNode,
    PlacementHint,
    Topology,
    TopologyLink,
    TopologyNode,
    WifiBand,
)

__all__ = [
    "Credentials",
    "DeviceDescription",
    "DeviceType",
    "DiscoveredDevice",
    "DiscoverySource",
    "MacAddress",
    "MeasurementResolution",
    "MeasurementSubject",
    "Medium",
    "MeshObservation",
    "MeshRole",
    "NetworkInterface",
    "NodeKind",
    "ObservedInterface",
    "ObservedLink",
    "ObservedNode",
    "PlacementHint",
    "Topology",
    "TopologyLink",
    "TopologyNode",
    "WifiBand",
    "parse_lan_address",
]
