"""Gemeinsamer Eingabekontext und Hilfsabfragen der Teilbewertungen."""

from __future__ import annotations

from dataclasses import dataclass

from fmo.domain.models import (
    HealthHistory,
    Medium,
    NodeKind,
    Topology,
    TopologyLink,
    TopologyNode,
)


@dataclass(frozen=True, slots=True)
class ScoringContext:
    topology: Topology
    history: HealthHistory | None = None

    def label(self, uid: str) -> str:
        node = self.topology.node(uid)
        if node is None:
            return uid
        return node.model or node.name or uid

    def repeaters(self) -> list[TopologyNode]:
        """AVM-Infrastruktur außer dem Master."""
        return [n for n in self.topology.infrastructure if n.uid != self.topology.root_uid]

    def connected_wlan_clients(self) -> list[tuple[TopologyNode, TopologyLink]]:
        """Erreichbare Clients mit WLAN-Anbindung (primärer Uplink)."""
        result: list[tuple[TopologyNode, TopologyLink]] = []
        for node in self.topology.clients:
            if node.hops is None:
                continue
            link = self.topology.uplink_of(node.uid)
            if link is not None and link.medium is Medium.WLAN:
                result.append((node, link))
        return result

    def is_access_point_node(self, uid: str) -> bool:
        node = self.topology.node(uid)
        return (
            node is not None
            and node.kind is not NodeKind.CLIENT
            and any(radio.node_uid == uid for radio in self.topology.access_points())
        )
