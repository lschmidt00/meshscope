"""Kompakte Erzeugung von Topologien für Bewertungstests."""

from __future__ import annotations

from dataclasses import replace

from fmo.domain.models import (
    DeviceType,
    Medium,
    MeshRole,
    NodeKind,
    PlacementHint,
    Topology,
    TopologyLink,
    TopologyNode,
    TopologyRadio,
    WifiBand,
)

MASTER = "m"


def node(
    uid: str,
    kind: NodeKind = NodeKind.CLIENT,
    *,
    parent: str | None = MASTER,
    hops: int | None = 1,
    uplink: str | None = None,
    supports_5ghz: bool | None = None,
    model: str | None = None,
) -> TopologyNode:
    return TopologyNode(
        uid=uid,
        mac=None,
        name=uid,
        model=model or uid,
        firmware_version=None,
        ip_address=None,
        kind=kind,
        device_type=DeviceType.ROUTER if kind is NodeKind.MESH_MASTER else DeviceType.UNKNOWN,
        mesh_role=MeshRole.MASTER if kind is NodeKind.MESH_MASTER else MeshRole.UNKNOWN,
        is_meshed=kind is not NodeKind.CLIENT,
        parent_uid=parent,
        hops=hops,
        uplink_uid=uplink,
        supports_5ghz=supports_5ghz,
    )


def master() -> TopologyNode:
    return node(MASTER, NodeKind.MESH_MASTER, parent=None, hops=0)


def link(
    uid: str,
    source: str,
    target: str,
    *,
    medium: Medium = Medium.WLAN,
    band: WifiBand | None = WifiBand.GHZ_5,
    signal: int | None = -60,
    cur: float | None = 800.0,
    max_rate: float | None = 1000.0,
    placement: PlacementHint | None = None,
    availability: int | None = 99,
    backhaul: bool = False,
    uplink: bool = True,
) -> TopologyLink:
    return TopologyLink(
        uid=uid,
        source_uid=source,
        target_uid=target,
        medium=medium,
        band=band if medium is Medium.WLAN else None,
        cur_rate_rx_mbps=cur,
        cur_rate_tx_mbps=cur,
        max_rate_rx_mbps=max_rate,
        max_rate_tx_mbps=max_rate,
        signal_dbm=signal,
        is_backhaul=backhaul,
        is_uplink=uplink,
        placement_hint=placement,
        availability_pct=availability,
    )


def radio(
    node_uid: str,
    band: WifiBand = WifiBand.GHZ_5,
    *,
    channel: int | None = 36,
    width: int | None = 80,
    utilization: int | None = 10,
    noise: int | None = -95,
    access_point: bool = True,
) -> TopologyRadio:
    return TopologyRadio(
        node_uid=node_uid,
        interface_uid=f"{node_uid}-{band.value}-{'ap' if access_point else 'up'}",
        band=band,
        is_access_point=access_point,
        channel=channel,
        channel_width_mhz=width,
        channel_utilization=utilization,
        noise_dbm=noise,
    )


def topology(
    nodes: list[TopologyNode],
    links: list[TopologyLink] | None = None,
    radios: list[TopologyRadio] | None = None,
) -> Topology:
    return Topology(
        root_uid=MASTER, nodes=tuple(nodes), links=tuple(links or ()), radios=tuple(radios or ())
    )


def repeater(
    uid: str, *uplinks: TopologyLink, hops: int = 1, parent: str = MASTER
) -> tuple[TopologyNode, list[TopologyLink]]:
    """Mesh-Repeater mit seinen Uplinks (der erste ist primär)."""
    fixed = [
        replace(uplink, target_uid=uid, source_uid=parent, is_backhaul=True) for uplink in uplinks
    ]
    repeater_node = node(
        uid,
        NodeKind.MESH_REPEATER,
        parent=parent,
        hops=hops,
        uplink=fixed[0].uid if fixed else None,
    )
    return repeater_node, fixed
