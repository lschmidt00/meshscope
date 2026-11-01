"""Regressionstests gegen einen realen, anonymisierten Export.

FRITZ!Box 6690 Cable (FRITZ!OS 8.25, Mesh-Liste Schema 8.7) mit FRITZ!Repeater 2400,
FRITZ!Box 7490 und FRITZ!WLAN Repeater 1750E – alle drei per WLAN direkt am Master,
jeweils über 2,4 und 5 GHz gleichzeitig.
"""

from __future__ import annotations

import json

import pytest

from fmo.domain.models import (
    DeviceType,
    Medium,
    NodeKind,
    PlacementHint,
    Topology,
    WifiBand,
)
from fmo.domain.topology.builder import build_topology
from fmo.infrastructure.fritz.meshlist import parse_mesh_nodes, parse_mesh_observation
from tests.fakes import FIXTURES

RAW = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def topology() -> Topology:
    return build_topology(parse_mesh_observation(RAW))


def _by_model(topology: Topology, model: str) -> str:
    return next(n.uid for n in topology.nodes if n.model == model)


def test_inventory_and_kinds(topology: Topology) -> None:
    counts = topology.count_by_kind()
    assert counts[NodeKind.MESH_MASTER] == 1
    assert counts[NodeKind.MESH_REPEATER] == 3
    assert counts[NodeKind.CLIENT] == 31
    assert len(topology.links) == 21
    office = topology.node(_by_model(topology, "FRITZ!Box 7490"))
    assert office is not None
    assert office.device_type is DeviceType.ROUTER
    assert office.firmware_version == "7.62"
    devices = {d.model: d.firmware_version for d in parse_mesh_nodes(RAW)}
    assert devices == {
        "FRITZ!Box 6690 Cable": "8.25",
        "FRITZ!Repeater 2400": "8.25",
        "FRITZ!Box 7490": "7.62",
        "FRITZ!WLAN Repeater 1750E": "7.32",
    }


def test_all_repeaters_hang_directly_on_master_with_two_bands(topology: Topology) -> None:
    root = topology.root_uid
    for model in ("FRITZ!Repeater 2400", "FRITZ!Box 7490", "FRITZ!WLAN Repeater 1750E"):
        node = topology.node(_by_model(topology, model))
        assert node is not None
        assert node.parent_uid == root
        assert node.hops == 1
        bands = {link.band for link in topology.uplinks_of(node.uid)}
        assert bands == {WifiBand.GHZ_2_4, WifiBand.GHZ_5}, model
        assert all(link.medium is Medium.WLAN for link in topology.uplinks_of(node.uid))


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        (
            "FRITZ!Repeater 2400",
            {WifiBand.GHZ_2_4: PlacementHint.OK, WifiBand.GHZ_5: PlacementHint.TOO_FAR},
        ),
        (
            "FRITZ!Box 7490",
            {WifiBand.GHZ_2_4: PlacementHint.TOO_CLOSE, WifiBand.GHZ_5: PlacementHint.OK},
        ),
        (
            "FRITZ!WLAN Repeater 1750E",
            {WifiBand.GHZ_2_4: PlacementHint.OK, WifiBand.GHZ_5: PlacementHint.TOO_FAR},
        ),
    ],
)
def test_avm_placement_hints(
    topology: Topology, model: str, expected: dict[WifiBand, PlacementHint]
) -> None:
    uid = _by_model(topology, model)
    assert {link.band: link.placement_hint for link in topology.uplinks_of(uid)} == expected


def test_signal_is_measured_at_target(topology: Topology) -> None:
    uid = _by_model(topology, "FRITZ!Repeater 2400")
    signals = {link.band: link.signal_dbm for link in topology.uplinks_of(uid)}
    assert signals == {WifiBand.GHZ_2_4: -60, WifiBand.GHZ_5: -79}  # tx_rcpi = am Repeater


def test_rates_when_avm_lists_repeater_as_node_1(topology: Topology) -> None:
    """``nl-110``: node_1 ist der 1750E, node_2 die 6690 – Raten dürfen nicht kippen."""
    uid = _by_model(topology, "FRITZ!WLAN Repeater 1750E")
    link = next(link for link in topology.uplinks_of(uid) if link.band is WifiBand.GHZ_2_4)
    assert link.uid == "nl-110"
    assert link.target_uid == uid
    assert (link.cur_rate_rx_mbps, link.cur_rate_tx_mbps) == (156.0, 196.0)
    assert link.signal_dbm == -67


def test_primary_uplink_follows_current_rate(topology: Topology) -> None:
    def primary_band(model: str) -> WifiBand | None:
        link = topology.uplink_of(_by_model(topology, model))
        assert link is not None
        return link.band

    assert primary_band("FRITZ!Box 7490") is WifiBand.GHZ_5
    assert primary_band("FRITZ!WLAN Repeater 1750E") is WifiBand.GHZ_2_4


def test_ip_addresses_come_from_mesh_list(topology: Topology) -> None:
    infrastructure = topology.infrastructure
    assert all(n.ip_address is not None for n in infrastructure)
    assert all(str(n.ip_address).startswith("192.168.178.") for n in infrastructure)


def test_interface_details_are_parsed() -> None:
    observation = parse_mesh_observation(RAW)
    master = next(n for n in observation.nodes if n.model == "FRITZ!Box 6690 Cable")
    ap5 = next(i for i in master.interfaces if i.name == "AP:5G:0")
    assert (ap5.opmode, ap5.channel, ap5.channel_width_mhz, ap5.channel_utilization) == (
        "AP",
        52,
        80,
        1,
    )
    repeater = next(n for n in observation.nodes if n.model == "FRITZ!Repeater 2400")
    uplink = next(i for i in repeater.interfaces if i.name == "UPLINK:5G:0")
    assert uplink.opmode == "REPEATER"
    assert uplink.placement_hint is PlacementHint.TOO_FAR
    lan = next(i for i in master.interfaces if i.name == "LAN:1")
    assert lan.opmode is None
    assert lan.channel is None
