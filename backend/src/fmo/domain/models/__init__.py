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
from fmo.domain.models.health import (
    ALGORITHM_VERSION,
    Finding,
    Grade,
    HealthCategory,
    HealthHistory,
    HealthScore,
    ScoreComponent,
    ScoringWeights,
    Severity,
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
    TopologyRadio,
    WifiBand,
)

__all__ = [
    "ALGORITHM_VERSION",
    "Credentials",
    "DeviceDescription",
    "DeviceType",
    "DiscoveredDevice",
    "DiscoverySource",
    "Finding",
    "Grade",
    "HealthCategory",
    "HealthHistory",
    "HealthScore",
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
    "ScoreComponent",
    "ScoringWeights",
    "Severity",
    "Topology",
    "TopologyLink",
    "TopologyNode",
    "TopologyRadio",
    "WifiBand",
    "parse_lan_address",
]
