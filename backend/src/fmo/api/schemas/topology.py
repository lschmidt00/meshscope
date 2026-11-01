"""Schemas der Mesh-Topologie."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from fmo.application.ports.repositories import SnapshotSummary, StoredSnapshot
from fmo.application.use_cases.topology import SnapshotPage
from fmo.domain.models import (
    DeviceType,
    Medium,
    MeshRole,
    NodeKind,
    PlacementHint,
    Topology,
    TopologyLink,
    TopologyNode,
    WifiBand,
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class TopologyNodeRead(_Frozen):
    uid: str
    mac: str | None
    name: str | None
    model: str | None
    firmware_version: str | None
    ip_address: str | None
    kind: NodeKind
    device_type: DeviceType
    mesh_role: MeshRole
    is_meshed: bool
    parent_uid: str | None = Field(description="Elternknoten Richtung Mesh Master")
    hops: int | None = Field(description="Verbindungen bis zum Master; null = nicht erreichbar")
    uplink_uid: str | None
    supports_5ghz: bool | None = Field(description="Für Geräte: 5-GHz-fähig (null = unbekannt)")

    @classmethod
    def from_domain(cls, node: TopologyNode) -> TopologyNodeRead:
        return cls(
            uid=node.uid,
            mac=node.mac.value if node.mac else None,
            name=node.name,
            model=node.model,
            firmware_version=node.firmware_version,
            ip_address=str(node.ip_address) if node.ip_address else None,
            kind=node.kind,
            device_type=node.device_type,
            mesh_role=node.mesh_role,
            is_meshed=node.is_meshed,
            parent_uid=node.parent_uid,
            hops=node.hops,
            uplink_uid=node.uplink_uid,
            supports_5ghz=node.supports_5ghz,
        )


class TopologyLinkRead(_Frozen):
    uid: str
    source_uid: str = Field(description="Master-näherer Knoten")
    target_uid: str
    medium: Medium
    band: WifiBand | None
    rate_rx_mbps: float | None
    rate_tx_mbps: float | None
    max_rate_rx_mbps: float | None
    max_rate_tx_mbps: float | None
    rate_ratio: float | None = Field(description="Aktuelle/maximale Rate (0…1)")
    signal_dbm: int | None
    is_backhaul: bool
    is_uplink: bool
    placement_hint: PlacementHint | None = Field(
        description="AVM-Standortbewertung des Repeater-Uplinks: ok, too_far, too_close"
    )
    availability_pct: int | None = Field(description="Verfügbarkeit der Verbindung in Prozent")

    @classmethod
    def from_domain(cls, link: TopologyLink) -> TopologyLinkRead:
        return cls(
            uid=link.uid,
            source_uid=link.source_uid,
            target_uid=link.target_uid,
            medium=link.medium,
            band=link.band,
            rate_rx_mbps=link.cur_rate_rx_mbps,
            rate_tx_mbps=link.cur_rate_tx_mbps,
            max_rate_rx_mbps=link.max_rate_rx_mbps,
            max_rate_tx_mbps=link.max_rate_tx_mbps,
            rate_ratio=link.rate_ratio,
            signal_dbm=link.signal_dbm,
            is_backhaul=link.is_backhaul,
            is_uplink=link.is_uplink,
            placement_hint=link.placement_hint,
            availability_pct=link.availability_pct,
        )


class TopologyStatsRead(_Frozen):
    nodes_by_kind: dict[NodeKind, int]
    infrastructure_count: int
    client_count: int
    max_hops: int | None
    unreachable_count: int


class TopologyRead(_Frozen):
    snapshot_id: int
    network_id: int
    captured_at: datetime
    structure_hash: str
    mesh_available: bool = Field(description="false = Gerät lieferte keine Mesh-Liste")
    root_uid: str | None
    stats: TopologyStatsRead
    nodes: list[TopologyNodeRead]
    links: list[TopologyLinkRead]

    @classmethod
    def from_stored(cls, stored: StoredSnapshot, *, include_clients: bool = True) -> TopologyRead:
        topology = stored.topology
        summary = stored.summary
        nodes = [n for n in topology.nodes if include_clients or n.kind is not NodeKind.CLIENT]
        visible = {n.uid for n in nodes}
        links = [
            link
            for link in topology.links
            if link.source_uid in visible and link.target_uid in visible
        ]
        return cls(
            snapshot_id=summary.id,
            network_id=summary.network_id,
            captured_at=summary.captured_at,
            structure_hash=summary.structure_hash,
            mesh_available=summary.mesh_available,
            root_uid=topology.root_uid,
            stats=_stats(topology),
            nodes=[TopologyNodeRead.from_domain(n) for n in nodes],
            links=[TopologyLinkRead.from_domain(link) for link in links],
        )


def _stats(topology: Topology) -> TopologyStatsRead:
    hops = [n.hops for n in topology.nodes if n.hops is not None]
    return TopologyStatsRead(
        nodes_by_kind=topology.count_by_kind(),
        infrastructure_count=len(topology.infrastructure),
        client_count=len(topology.clients),
        max_hops=max(hops) if hops else None,
        unreachable_count=sum(1 for n in topology.nodes if n.hops is None),
    )


class SnapshotSummaryRead(_Frozen):
    id: int
    captured_at: datetime
    structure_hash: str
    mesh_available: bool
    node_count: int
    infrastructure_count: int
    link_count: int

    @classmethod
    def from_domain(cls, summary: SnapshotSummary) -> SnapshotSummaryRead:
        return cls(
            id=summary.id,
            captured_at=summary.captured_at,
            structure_hash=summary.structure_hash,
            mesh_available=summary.mesh_available,
            node_count=summary.node_count,
            infrastructure_count=summary.infrastructure_count,
            link_count=summary.link_count,
        )


class SnapshotPageRead(_Frozen):
    items: list[SnapshotSummaryRead]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_page(cls, page: SnapshotPage) -> SnapshotPageRead:
        return cls(
            items=[SnapshotSummaryRead.from_domain(s) for s in page.items],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
        )
