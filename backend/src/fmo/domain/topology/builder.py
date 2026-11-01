"""Aufbau des gerichteten Topologie-Graphen aus einer Mesh-Beobachtung.

Algorithmus:

1. **Bereinigen**: getrennte Verbindungen, Selbstschleifen und Verweise auf unbekannte Knoten
   verwerfen; doppelte Einträge (jede Verbindung steht bei beiden Schnittstellen) zusammenführen.
2. **Klassifizieren** aller Knoten (siehe ``classifier``).
3. **Wurzel** bestimmen: Mesh Master; sonst das angegebene Gerät (``root_mac``); sonst die
   erste FRITZ!Box.
4. **Breitensuche** ab der Wurzel. Clients sind Blätter – über sie wird nicht weitergesucht.
   Hat ein Knoten mehrere Kandidaten auf derselben Ebene, gewinnt als primärer Uplink:
   LAN > Powerline > WLAN, dann die höhere aktuelle Rate, dann die höhere Maximalrate, dann
   das höhere Band. Alle Verbindungen zum gewählten Elternknoten gelten als Uplinks
   (FRITZ!-Repeater nutzen 2,4 und 5 GHz oft gleichzeitig als Backhaul).
5. **Ausrichten**: Jede Verbindung zeigt vom master-näheren zum master-ferneren Knoten;
   Raten und Signalstärke werden auf die Sicht des Zielknotens umgerechnet. AVM liefert
   ``rx``/``tx`` aus Sicht von ``node_1`` (verifiziert an einem realen Export, FRITZ!OS 8.25).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping

from fmo.domain.models import DeviceType, MacAddress
from fmo.domain.models.topology import (
    Medium,
    MeshObservation,
    NodeKind,
    ObservedLink,
    ObservedNode,
    Topology,
    TopologyLink,
    TopologyNode,
    TopologyRadio,
    WifiBand,
)
from fmo.domain.topology.classifier import classify_node

Classified = Mapping[str, tuple[NodeKind, DeviceType]]

_MEDIUM_RANK = {Medium.LAN: 0, Medium.PLC: 1, Medium.WLAN: 2, Medium.UNKNOWN: 9}
_BAND_RANK = {WifiBand.GHZ_6: 0, WifiBand.GHZ_5: 1, WifiBand.GHZ_2_4: 2, None: 3}


def build_topology(observation: MeshObservation, *, root_mac: MacAddress | None = None) -> Topology:
    nodes = {node.uid: node for node in observation.nodes}
    links = deduplicate_links(observation.links, known_uids=nodes.keys())
    classified = {uid: classify_node(node) for uid, node in nodes.items()}

    root_uid = _select_root(nodes, classified, root_mac)
    parents, hops, uplinks = _spanning_tree(root_uid, links, classified)

    topology_nodes = tuple(
        TopologyNode(
            uid=uid,
            mac=node.mac,
            name=node.name,
            model=node.model,
            firmware_version=node.firmware_version,
            ip_address=node.ip_address,
            kind=classified[uid][0],
            device_type=classified[uid][1],
            mesh_role=node.mesh_role,
            is_meshed=node.is_meshed,
            parent_uid=parents.get(uid),
            hops=hops.get(uid),
            uplink_uid=uplinks.get(uid),
            supports_5ghz=supports_5ghz(node, links),
        )
        for uid, node in nodes.items()
    )
    topology_links = tuple(
        _orient(link, hops, classified, is_uplink=_connects_to_parent(link, parents))
        for link in links
    )
    radios = tuple(
        radio
        for uid, node in nodes.items()
        if classified[uid][0].is_infrastructure
        for radio in _radios(node)
    )
    return Topology(root_uid=root_uid, nodes=topology_nodes, links=topology_links, radios=radios)


_FIVE_GHZ_MODES = frozenset({"a", "ac"})
_LEGACY_MODES = frozenset({"b", "g", "n"})


def supports_5ghz(node: ObservedNode, links: Iterable[ObservedLink]) -> bool | None:
    """Leitet die 5-GHz-Fähigkeit eines Geräts ab.

    ``True``: 802.11a/ac angegeben, ein 5/6-GHz-Kanal genutzt oder eine 5/6-GHz-Verbindung
    besteht. ``False``: nur 802.11b/g/n angegeben. Sonst unbekannt (z. B. nur „ax“, das es
    auch als reines 2,4-GHz-Gerät gibt).
    """
    if any(
        link.band in {WifiBand.GHZ_5, WifiBand.GHZ_6}
        for link in links
        if node.uid in {link.node_1_uid, link.node_2_uid}
    ):
        return True
    modes: set[str] = set()
    for interface in node.interfaces:
        modes.update(interface.phymodes)
        if interface.band in {WifiBand.GHZ_5, WifiBand.GHZ_6} and interface.opmode == "STATION":
            return True
    if modes & _FIVE_GHZ_MODES:
        return True
    if modes and modes <= _LEGACY_MODES:
        return False
    return None


def _radios(node: ObservedNode) -> Iterable[TopologyRadio]:
    for interface in node.interfaces:
        opmode = (interface.opmode or "").upper()
        if interface.medium is not Medium.WLAN or interface.band is None:
            continue
        if opmode not in {"AP", "REPEATER"}:
            continue
        yield TopologyRadio(
            node_uid=node.uid,
            interface_uid=interface.uid,
            band=interface.band,
            is_access_point=opmode == "AP",
            channel=interface.channel,
            channel_width_mhz=interface.channel_width_mhz,
            channel_utilization=interface.channel_utilization,
            noise_dbm=interface.noise_dbm,
        )


def deduplicate_links(
    links: Iterable[ObservedLink], *, known_uids: Iterable[str]
) -> list[ObservedLink]:
    """Entfernt getrennte, ungültige und doppelte Verbindungen (stabile Reihenfolge)."""
    known = set(known_uids)
    unique: dict[tuple[str, ...], ObservedLink] = {}
    for link in links:
        if not link.connected or link.node_1_uid == link.node_2_uid:
            continue
        if link.node_1_uid not in known or link.node_2_uid not in known:
            continue
        key = _link_key(link)
        existing = unique.get(key)
        unique[key] = _richer(existing, link) if existing else link
    return list(unique.values())


def _link_key(link: ObservedLink) -> tuple[str, ...]:
    if link.uid:
        return ("uid", link.uid)
    end_1 = (link.node_1_uid, link.interface_1_uid or "")
    end_2 = (link.node_2_uid, link.interface_2_uid or "")
    first, second = sorted([end_1, end_2])
    return ("pair", *first, *second, link.medium.value)


def _richer(a: ObservedLink, b: ObservedLink) -> ObservedLink:
    """Behält den Eintrag mit mehr bekannten Messwerten."""

    def score(link: ObservedLink) -> int:
        values = (
            link.cur_rate_rx_mbps,
            link.cur_rate_tx_mbps,
            link.max_rate_rx_mbps,
            link.max_rate_tx_mbps,
            link.signal_1_dbm,
            link.signal_2_dbm,
            link.band,
        )
        return sum(value is not None for value in values)

    return b if score(b) > score(a) else a


def _select_root(
    nodes: dict[str, ObservedNode],
    classified: Classified,
    root_mac: MacAddress | None,
) -> str | None:
    for uid, (kind, _) in classified.items():
        if kind is NodeKind.MESH_MASTER:
            return uid
    if root_mac is not None:
        for uid, node in nodes.items():
            if node.mac == root_mac:
                return uid
    for uid, (kind, _) in classified.items():
        if kind is NodeKind.AVM_ROUTER:
            return uid
    return None


def _link_rank(link: ObservedLink) -> tuple[int, float, float, int]:
    current = [r for r in (link.cur_rate_rx_mbps, link.cur_rate_tx_mbps) if r is not None]
    current_avg = sum(current) / len(current) if current else 0.0
    best_max = max(link.max_rate_rx_mbps or 0.0, link.max_rate_tx_mbps or 0.0)
    band_rank = _BAND_RANK[link.band] if link.medium is Medium.WLAN else 0
    return (_MEDIUM_RANK[link.medium], -current_avg, -best_max, band_rank)


def _spanning_tree(
    root_uid: str | None,
    links: list[ObservedLink],
    classified: Classified,
) -> tuple[dict[str, str], dict[str, int], dict[str, str]]:
    parents: dict[str, str] = {}
    hops: dict[str, int] = {}
    uplinks: dict[str, str] = {}
    if root_uid is None:
        return parents, hops, uplinks

    adjacency: dict[str, list[tuple[str, ObservedLink]]] = defaultdict(list)
    for link in links:
        adjacency[link.node_1_uid].append((link.node_2_uid, link))
        adjacency[link.node_2_uid].append((link.node_1_uid, link))

    hops[root_uid] = 0
    frontier = [root_uid]
    depth = 0
    while frontier:
        depth += 1
        best: dict[str, tuple[tuple[int, float, float, int], str, ObservedLink]] = {}
        for current in frontier:
            if current != root_uid and classified[current][0] is NodeKind.CLIENT:
                continue  # Clients leiten nicht weiter
            for neighbour, link in adjacency[current]:
                if neighbour in hops:
                    continue
                candidate = (_link_rank(link), current, link)
                if neighbour not in best or candidate[0] < best[neighbour][0]:
                    best[neighbour] = candidate
        next_frontier: list[str] = []
        for neighbour, (_, parent, link) in best.items():
            hops[neighbour] = depth
            parents[neighbour] = parent
            uplinks[neighbour] = link.uid
            next_frontier.append(neighbour)
        frontier = next_frontier
    return parents, hops, uplinks


def _connects_to_parent(link: ObservedLink, parents: Mapping[str, str]) -> bool:
    return (
        parents.get(link.node_2_uid) == link.node_1_uid
        or parents.get(link.node_1_uid) == link.node_2_uid
    )


def _orient(
    link: ObservedLink,
    hops: dict[str, int],
    classified: Classified,
    *,
    is_uplink: bool,
) -> TopologyLink:
    unreachable = 1 << 30
    h1 = hops.get(link.node_1_uid, unreachable)
    h2 = hops.get(link.node_2_uid, unreachable)
    # AVM-Werte gelten aus Sicht von node_1 (rx = node_1 empfängt, rx_rcpi = an node_1 gemessen).
    # Ergebnis: rx = Empfang am Zielknoten (Downlink), tx = Senden des Zielknotens (Uplink).
    if h2 < h1:  # node_2 ist master-näher → Ziel ist node_1
        source, target = link.node_2_uid, link.node_1_uid
        rx, tx = link.cur_rate_rx_mbps, link.cur_rate_tx_mbps
        max_rx, max_tx = link.max_rate_rx_mbps, link.max_rate_tx_mbps
        signal = link.signal_1_dbm if link.signal_1_dbm is not None else link.signal_2_dbm
    else:  # Ziel ist node_2: dessen Empfang ist das Senden von node_1
        source, target = link.node_1_uid, link.node_2_uid
        rx, tx = link.cur_rate_tx_mbps, link.cur_rate_rx_mbps
        max_rx, max_tx = link.max_rate_tx_mbps, link.max_rate_rx_mbps
        signal = link.signal_2_dbm if link.signal_2_dbm is not None else link.signal_1_dbm
    return TopologyLink(
        uid=link.uid,
        source_uid=source,
        target_uid=target,
        medium=link.medium,
        band=link.band,
        cur_rate_rx_mbps=rx,
        cur_rate_tx_mbps=tx,
        max_rate_rx_mbps=max_rx,
        max_rate_tx_mbps=max_tx,
        signal_dbm=signal,
        is_backhaul=classified[source][0].is_infrastructure
        and classified[target][0].is_infrastructure,
        is_uplink=is_uplink,
        placement_hint=link.placement_hint,
        availability_pct=link.availability_pct,
    )
