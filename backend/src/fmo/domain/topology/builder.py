"""Aufbau des gerichteten Topologie-Graphen aus einer Mesh-Beobachtung.

Algorithmus:

1. **Bereinigen**: getrennte Verbindungen, Selbstschleifen und Verweise auf unbekannte Knoten
   verwerfen; doppelte Einträge (jede Verbindung steht bei beiden Schnittstellen) zusammenführen.
2. **Klassifizieren** aller Knoten (siehe ``classifier``).
3. **Wurzel** bestimmen: Mesh Master; sonst das angegebene Gerät (``root_mac``); sonst die
   erste FRITZ!Box.
4. **Breitensuche** ab der Wurzel. Clients sind Blätter – über sie wird nicht weitergesucht.
   Hat ein Knoten mehrere Kandidaten auf derselben Ebene, gewinnt die beste Verbindung:
   LAN > Powerline > WLAN 6 GHz > 5 GHz > 2,4 GHz > unbekannt, danach die höhere Maximalrate.
5. **Ausrichten**: Jede Verbindung zeigt vom master-näheren zum master-ferneren Knoten;
   Empfangs-/Senderaten werden dabei auf die Sicht des Zielknotens umgerechnet.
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
        )
        for uid, node in nodes.items()
    )
    uplink_ids = set(uplinks.values())
    topology_links = tuple(
        _orient(link, hops, classified, is_uplink=link.uid in uplink_ids) for link in links
    )
    return Topology(root_uid=root_uid, nodes=topology_nodes, links=topology_links)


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
            link.signal_dbm,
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


def _link_rank(link: ObservedLink) -> tuple[int, int, float]:
    best_rate = max(link.max_rate_rx_mbps or 0.0, link.max_rate_tx_mbps or 0.0)
    band_rank = _BAND_RANK[link.band] if link.medium is Medium.WLAN else 0
    return (_MEDIUM_RANK[link.medium], band_rank, -best_rate)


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
        best: dict[str, tuple[tuple[int, int, float], str, ObservedLink]] = {}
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
    # Annahme (zu verifizieren): AVM-Raten gelten aus Sicht von node_1 (rx = node_1 empfängt).
    # Ergebnis: rx = Empfang am Zielknoten (Downlink), tx = Senden des Zielknotens (Uplink).
    if h2 < h1:  # node_2 ist master-näher → Ziel ist node_1
        source, target = link.node_2_uid, link.node_1_uid
        rx, tx = link.cur_rate_rx_mbps, link.cur_rate_tx_mbps
        max_rx, max_tx = link.max_rate_rx_mbps, link.max_rate_tx_mbps
    else:  # Ziel ist node_2: dessen Empfang ist das Senden von node_1
        source, target = link.node_1_uid, link.node_2_uid
        rx, tx = link.cur_rate_tx_mbps, link.cur_rate_rx_mbps
        max_rx, max_tx = link.max_rate_tx_mbps, link.max_rate_rx_mbps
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
        signal_dbm=link.signal_dbm,
        is_backhaul=classified[source][0].is_infrastructure
        and classified[target][0].is_infrastructure,
        is_uplink=is_uplink,
    )
