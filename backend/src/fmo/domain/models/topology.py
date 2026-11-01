"""Domänenmodelle der Mesh-Topologie.

Zwei Ebenen:

* **Beobachtung** (``Observed*``, ``MeshObservation``): neutral aufbereitete Rohdaten aus
  der AVM-Mesh-Liste – ungerichtet, evtl. doppelt, inkl. getrennter Verbindungen.
* **Topologie** (``TopologyNode``, ``TopologyLink``, ``Topology``): bereinigter, gerichteter
  Graph mit klassifizierten Knoten, Uplinks und Hop-Distanzen zum Mesh Master.
"""

from __future__ import annotations

import hashlib
import ipaddress
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from fmo.domain.models.device import DeviceType, MeshRole
from fmo.domain.models.mac import MacAddress


class NodeKind(StrEnum):
    """Rolle eines Knotens in der Topologie (Phase-4-Klassifikation)."""

    MESH_MASTER = "mesh_master"
    """Verwaltet das Mesh (immer eine FRITZ!Box)."""

    MESH_REPEATER = "mesh_repeater"
    """AVM-Gerät im Mesh, das vom Master gesteuert wird (Repeater oder FRITZ!Box)."""

    AVM_ROUTER = "avm_router"
    """FRITZ!Box außerhalb des Mesh (z. B. als einfacher IP-Client)."""

    REPEATER = "repeater"
    """AVM-Repeater außerhalb des Mesh."""

    POWERLINE = "powerline"
    """FRITZ!Powerline-Adapter (im Mesh oder nicht)."""

    CLIENT = "client"
    """Endgerät (Laptop, Smartphone, …) oder Fremdgerät."""

    @property
    def is_infrastructure(self) -> bool:
        return self is not NodeKind.CLIENT


class Medium(StrEnum):
    LAN = "lan"
    WLAN = "wlan"
    PLC = "plc"
    """Powerline (Stromnetz)."""
    UNKNOWN = "unknown"


class WifiBand(StrEnum):
    GHZ_2_4 = "2.4GHz"
    GHZ_5 = "5GHz"
    GHZ_6 = "6GHz"

    @property
    def label(self) -> str:
        """Anzeigeform, z. B. „2,4 GHz“."""
        return {"2.4GHz": "2,4 GHz", "5GHz": "5 GHz", "6GHz": "6 GHz"}[self.value]


class PlacementHint(StrEnum):
    """Standortbewertung, die AVM selbst je Repeater-Uplink meldet (``client_position``)."""

    OK = "ok"
    TOO_FAR = "too_far"
    """Repeater steht zu weit vom übergeordneten Gerät entfernt."""
    TOO_CLOSE = "too_close"
    """Repeater steht unnötig nah – er könnte weiter entfernt mehr Fläche abdecken."""


IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


# --------------------------------------------------------------------------- Beobachtung
@dataclass(frozen=True, slots=True)
class ObservedInterface:
    uid: str
    name: str
    medium: Medium
    mac: MacAddress | None = None
    band: WifiBand | None = None
    opmode: str | None = None
    """WLAN-Betriebsart laut AVM: ``AP``, ``REPEATER`` (Uplink eines Repeaters), ``STATION``."""
    channel: int | None = None
    channel_width_mhz: int | None = None
    channel_utilization: int | None = None
    """Kanalauslastung in Prozent (laut AVM)."""
    placement_hint: PlacementHint | None = None
    noise_dbm: int | None = None
    """Rauschpegel des Funkkanals (AVM: ``anpi``)."""
    phymodes: tuple[str, ...] = ()
    """Unterstützte WLAN-Standards, z. B. ``("b", "g", "n")`` oder ``("a", "n", "ac", "ax")``."""


@dataclass(frozen=True, slots=True)
class ObservedNode:
    uid: str
    mac: MacAddress | None
    name: str | None
    model: str | None
    manufacturer: str | None
    firmware_version: str | None
    mesh_role: MeshRole
    is_meshed: bool
    ip_address: IPAddress | None = None
    interfaces: tuple[ObservedInterface, ...] = ()


@dataclass(frozen=True, slots=True)
class ObservedLink:
    uid: str
    node_1_uid: str
    node_2_uid: str
    medium: Medium
    connected: bool = True
    band: WifiBand | None = None
    interface_1_uid: str | None = None
    interface_2_uid: str | None = None
    cur_rate_rx_mbps: float | None = None
    cur_rate_tx_mbps: float | None = None
    max_rate_rx_mbps: float | None = None
    max_rate_tx_mbps: float | None = None
    signal_1_dbm: int | None = None
    """Signalstärke, gemessen an ``node_1`` (AVM: ``rx_rcpi``)."""
    signal_2_dbm: int | None = None
    """Signalstärke, gemessen an ``node_2`` (AVM: ``tx_rcpi``)."""
    placement_hint: PlacementHint | None = None
    """AVM-Standortbewertung des Repeater-Uplinks dieser Verbindung."""
    availability_pct: int | None = None
    """Verfügbarkeit der Verbindung in Prozent (Minimum aus rx/tx, AVM: ``cur_availability_*``)."""


@dataclass(frozen=True, slots=True)
class MeshObservation:
    nodes: tuple[ObservedNode, ...]
    links: tuple[ObservedLink, ...]


# --------------------------------------------------------------------------- Topologie
@dataclass(frozen=True, slots=True)
class TopologyNode:
    uid: str
    mac: MacAddress | None
    name: str | None
    model: str | None
    firmware_version: str | None
    ip_address: IPAddress | None
    kind: NodeKind
    device_type: DeviceType
    mesh_role: MeshRole
    is_meshed: bool
    parent_uid: str | None = None
    hops: int | None = None
    """Anzahl der Verbindungen bis zum Master (Master = 0, nicht erreichbar = ``None``)."""
    uplink_uid: str | None = None
    supports_5ghz: bool | None = None
    """Für Clients: unterstützt 5 GHz (aus den WLAN-Standards abgeleitet); ``None`` = unbekannt."""


@dataclass(frozen=True, slots=True)
class TopologyRadio:
    """Funkmodul eines AVM-Geräts (Access Point oder Repeater-Uplink)."""

    node_uid: str
    interface_uid: str
    band: WifiBand
    is_access_point: bool
    """``True`` für ``AP``-Schnittstellen, ``False`` für Repeater-Uplinks (``REPEATER``)."""
    channel: int | None
    channel_width_mhz: int | None
    channel_utilization: int | None
    noise_dbm: int | None


@dataclass(frozen=True, slots=True)
class TopologyLink:
    """Gerichtete Verbindung: ``source`` liegt näher am Master als ``target``.

    Raten aus Sicht des Ziels: ``rx`` = Empfang am Zielknoten (Downlink), ``tx`` = Senden.
    """

    uid: str
    source_uid: str
    target_uid: str
    medium: Medium
    band: WifiBand | None
    cur_rate_rx_mbps: float | None
    cur_rate_tx_mbps: float | None
    max_rate_rx_mbps: float | None
    max_rate_tx_mbps: float | None
    signal_dbm: int | None
    """Signalstärke am Zielknoten (Fallback: am Quellknoten)."""
    is_backhaul: bool
    """Verbindung zwischen zwei Infrastrukturknoten (Mesh-Backbone)."""
    is_uplink: bool
    """Verbindung zwischen Zielknoten und seinem Elternknoten. Repeater nutzen oft mehrere
    Bänder gleichzeitig – dann sind mehrere Verbindungen Uplinks; die primäre steht in
    ``TopologyNode.uplink_uid``."""
    placement_hint: PlacementHint | None = None
    availability_pct: int | None = None

    @property
    def rate_ratio(self) -> float | None:
        """Verhältnis aktuelle/maximale Rate (Mittel aus rx/tx), 0…1."""
        ratios = [
            cur / max_
            for cur, max_ in (
                (self.cur_rate_rx_mbps, self.max_rate_rx_mbps),
                (self.cur_rate_tx_mbps, self.max_rate_tx_mbps),
            )
            if cur is not None and max_
        ]
        if not ratios:
            return None
        return round(min(sum(ratios) / len(ratios), 1.0), 4)


@dataclass(frozen=True, slots=True)
class Topology:
    root_uid: str | None
    nodes: tuple[TopologyNode, ...]
    links: tuple[TopologyLink, ...]
    radios: tuple[TopologyRadio, ...] = ()
    _index: dict[str, TopologyNode] = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_index", {node.uid: node for node in self.nodes})

    def node(self, uid: str) -> TopologyNode | None:
        return self._index.get(uid)

    @property
    def root(self) -> TopologyNode | None:
        return self.node(self.root_uid) if self.root_uid else None

    @property
    def infrastructure(self) -> tuple[TopologyNode, ...]:
        return tuple(n for n in self.nodes if n.kind.is_infrastructure)

    @property
    def clients(self) -> tuple[TopologyNode, ...]:
        return tuple(n for n in self.nodes if n.kind is NodeKind.CLIENT)

    def children(self, uid: str) -> tuple[TopologyNode, ...]:
        return tuple(n for n in self.nodes if n.parent_uid == uid)

    def uplink_of(self, uid: str) -> TopologyLink | None:
        node = self.node(uid)
        if node is None or node.uplink_uid is None:
            return None
        return next((link for link in self.links if link.uid == node.uplink_uid), None)

    def uplinks_of(self, uid: str) -> tuple[TopologyLink, ...]:
        """Alle Uplink-Verbindungen eines Knotens (z. B. 2,4 und 5 GHz gleichzeitig)."""
        return tuple(link for link in self.links if link.is_uplink and link.target_uid == uid)

    def path_to_root(self, uid: str) -> tuple[TopologyNode, ...]:
        """Knoten vom gegebenen Knoten bis einschließlich Master; leer, wenn nicht erreichbar."""
        path: list[TopologyNode] = []
        current = self.node(uid)
        while current is not None:
            path.append(current)
            if current.uid == self.root_uid:
                return tuple(path)
            current = self.node(current.parent_uid) if current.parent_uid else None
        return ()

    def access_points(self) -> tuple[TopologyRadio, ...]:
        return tuple(radio for radio in self.radios if radio.is_access_point)

    def count_by_kind(self) -> dict[NodeKind, int]:
        counts = Counter(node.kind for node in self.nodes)
        return {kind: counts.get(kind, 0) for kind in NodeKind}

    def iter_tree(self) -> Iterator[tuple[TopologyNode, int]]:
        """Tiefensuche ab dem Master: (Knoten, Tiefe). Nicht erreichbare Knoten folgen am Ende."""
        seen: set[str] = set()

        def walk(node: TopologyNode, depth: int) -> Iterator[tuple[TopologyNode, int]]:
            seen.add(node.uid)
            yield node, depth
            for child in sorted(self.children(node.uid), key=_tree_order):
                if child.uid not in seen:
                    yield from walk(child, depth + 1)

        if self.root is not None:
            yield from walk(self.root, 0)
        for node in sorted(self.nodes, key=_tree_order):
            if node.uid not in seen:
                seen.add(node.uid)
                yield node, 0

    def structure_hash(self) -> str:
        """Fingerabdruck der Infrastruktur und ihrer Uplinks – ohne Raten und Clients.

        Ändert sich nur, wenn Geräte hinzukommen/wegfallen, ihre Rolle wechseln oder sich
        anders anbinden (z. B. Repeater verliert die 5-GHz-Anbindung oder wechselt auf LAN).
        Berücksichtigt die Menge aller Uplinks, nicht die primäre Verbindung – diese kann bei
        Mehrband-Anbindung mit den aktuellen Raten wechseln.
        """
        parts: list[str] = []
        for node in sorted(self.infrastructure, key=lambda n: (str(n.mac), n.uid)):
            parent = self.node(node.parent_uid) if node.parent_uid else None
            uplinks = sorted(
                f"{link.medium.value}:{link.band.value if link.band else '-'}"
                for link in self.uplinks_of(node.uid)
            )
            parts.append(
                "|".join(
                    [
                        str(node.mac or node.uid),
                        node.kind.value,
                        str(parent.mac or parent.uid) if parent else "-",
                        ",".join(uplinks) or "-",
                    ]
                )
            )
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()


_KIND_ORDER = {kind: index for index, kind in enumerate(NodeKind)}


def _tree_order(node: TopologyNode) -> tuple[int, str]:
    return (_KIND_ORDER[node.kind], (node.name or node.model or node.uid).lower())
