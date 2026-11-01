from __future__ import annotations

import ipaddress
import json
from dataclasses import replace

import pytest

from fmo.domain.models import (
    DeviceType,
    MacAddress,
    Medium,
    MeshObservation,
    MeshRole,
    NodeKind,
    ObservedLink,
    ObservedNode,
    Topology,
    WifiBand,
)
from fmo.domain.topology.builder import build_topology, deduplicate_links
from fmo.domain.topology.classifier import classify_node
from fmo.infrastructure.fritz.meshlist import parse_mesh_observation
from tests.fakes import FIXTURES

RAW = json.loads((FIXTURES / "meshlist_topology.json").read_text(encoding="utf-8"))


@pytest.fixture
def topology() -> Topology:
    return build_topology(parse_mesh_observation(RAW))


def _node(uid: str, **kwargs: object) -> ObservedNode:
    defaults: dict[str, object] = {
        "mac": None,
        "name": uid,
        "model": None,
        "manufacturer": None,
        "firmware_version": None,
        "mesh_role": MeshRole.UNKNOWN,
        "is_meshed": False,
    }
    defaults.update(kwargs)
    return ObservedNode(uid=uid, **defaults)  # type: ignore[arg-type]


def _link(uid: str, a: str, b: str, medium: Medium = Medium.LAN, **kwargs: object) -> ObservedLink:
    return ObservedLink(uid=uid, node_1_uid=a, node_2_uid=b, medium=medium, **kwargs)  # type: ignore[arg-type]


class TestClassification:
    @pytest.mark.parametrize(
        ("kwargs", "kind", "device_type"),
        [
            (
                {"model": "FRITZ!Box 6690 Cable", "mesh_role": MeshRole.MASTER, "is_meshed": True},
                NodeKind.MESH_MASTER,
                DeviceType.ROUTER,
            ),
            (
                {"model": None, "mesh_role": MeshRole.MASTER},
                NodeKind.MESH_MASTER,
                DeviceType.ROUTER,
            ),
            (
                {"model": "FRITZ!Repeater 2400", "mesh_role": MeshRole.REPEATER, "is_meshed": True},
                NodeKind.MESH_REPEATER,
                DeviceType.REPEATER,
            ),
            (
                {"model": "FRITZ!Box 7490", "mesh_role": MeshRole.REPEATER, "is_meshed": True},
                NodeKind.MESH_REPEATER,
                DeviceType.ROUTER,
            ),
            (
                {
                    "model": "FRITZ!Powerline 1260E",
                    "mesh_role": MeshRole.REPEATER,
                    "is_meshed": True,
                },
                NodeKind.POWERLINE,
                DeviceType.POWERLINE,
            ),
            (
                {"model": "FRITZ!Box 7530", "mesh_role": MeshRole.NONE},
                NodeKind.AVM_ROUTER,
                DeviceType.ROUTER,
            ),
            (
                {"model": "FRITZ!WLAN Repeater 310", "mesh_role": MeshRole.NONE},
                NodeKind.REPEATER,
                DeviceType.REPEATER,
            ),
            (
                {"model": "FRITZ!Smart Gateway", "manufacturer": "AVM"},
                NodeKind.CLIENT,
                DeviceType.UNKNOWN,
            ),
            ({"model": "SmartTV", "manufacturer": "Example"}, NodeKind.CLIENT, DeviceType.UNKNOWN),
        ],
    )
    def test_rules(
        self, kwargs: dict[str, object], kind: NodeKind, device_type: DeviceType
    ) -> None:
        assert classify_node(_node("x", **kwargs)) == (kind, device_type)

    def test_fixture_kinds(self, topology: Topology) -> None:
        kinds = {n.uid: n.kind for n in topology.nodes}
        assert kinds == {
            "n-box": NodeKind.MESH_MASTER,
            "n-rep": NodeKind.MESH_REPEATER,
            "n-7490": NodeKind.MESH_REPEATER,
            "n-1750": NodeKind.MESH_REPEATER,
            "n-plc": NodeKind.POWERLINE,
            "n-plc2": NodeKind.POWERLINE,
            "n-laptop": NodeKind.CLIENT,
            "n-phone": NodeKind.CLIENT,
            "n-tv": NodeKind.CLIENT,
        }
        assert topology.node("n-7490").device_type is DeviceType.ROUTER  # type: ignore[union-attr]
        assert topology.count_by_kind()[NodeKind.MESH_REPEATER] == 3


class TestStructure:
    def test_root_hops_and_parents(self, topology: Topology) -> None:
        assert topology.root_uid == "n-box"
        expected = {
            "n-box": (None, 0),
            "n-rep": ("n-box", 1),
            "n-7490": ("n-box", 1),
            "n-plc": ("n-box", 1),
            "n-laptop": ("n-box", 1),
            "n-1750": ("n-rep", 2),
            "n-phone": ("n-rep", 2),
            "n-plc2": ("n-plc", 2),
            "n-tv": ("n-1750", 3),
        }
        assert {n.uid: (n.parent_uid, n.hops) for n in topology.nodes} == expected

    def test_links_are_cleaned(self, topology: Topology) -> None:
        assert sorted(link.uid for link in topology.links) == [
            "nl-1",
            "nl-11",
            "nl-2",
            "nl-3",
            "nl-4",
            "nl-5",
            "nl-6",
            "nl-7",
            "nl-8",
        ]  # nl-9 getrennt, nl-10 verweist auf unbekannten Knoten, Duplikate entfernt

    def test_lan_is_primary_uplink_and_all_parent_links_are_uplinks(
        self, topology: Topology
    ) -> None:
        uplink = topology.uplink_of("n-7490")
        assert uplink is not None
        assert uplink.uid == "nl-2"
        assert uplink.medium is Medium.LAN
        alternative = next(link for link in topology.links if link.uid == "nl-11")
        assert alternative.is_uplink  # zweite Verbindung zum selben Elternknoten
        assert alternative.is_backhaul
        assert {link.uid for link in topology.uplinks_of("n-7490")} == {"nl-2", "nl-11"}

    def test_orientation_and_rates_from_target_perspective(self, topology: Topology) -> None:
        link = topology.uplink_of("n-rep")
        assert link is not None
        assert (link.source_uid, link.target_uid) == ("n-box", "n-rep")
        assert link.band is WifiBand.GHZ_5
        assert link.cur_rate_rx_mbps == 1200.0  # Senderate von node_1 = Empfang am Repeater
        assert link.cur_rate_tx_mbps == 866.0
        assert link.max_rate_rx_mbps == 1201.0
        assert link.signal_dbm == -58
        assert link.rate_ratio == pytest.approx((1200 / 1201 + 866 / 1201) / 2, abs=1e-4)
        assert link.is_backhaul
        assert link.is_uplink

    def test_two_hop_repeater_on_2_4_ghz(self, topology: Topology) -> None:
        link = topology.uplink_of("n-1750")
        assert link is not None
        assert link.band is WifiBand.GHZ_2_4
        assert link.signal_dbm == -70
        assert [n.uid for n in topology.path_to_root("n-tv")] == [
            "n-tv",
            "n-1750",
            "n-rep",
            "n-box",
        ]

    def test_powerline_link(self, topology: Topology) -> None:
        link = topology.uplink_of("n-plc2")
        assert link is not None
        assert link.medium is Medium.PLC
        assert link.band is None
        assert link.signal_dbm is None

    def test_client_links_are_not_backhaul(self, topology: Topology) -> None:
        client_link = topology.uplink_of("n-phone")
        assert client_link is not None
        assert not client_link.is_backhaul
        assert client_link.signal_dbm is None  # RCPI 255 = nicht verfügbar

    def test_iter_tree_depth_first(self, topology: Topology) -> None:
        order = [(node.uid, depth) for node, depth in topology.iter_tree()]
        assert order[0] == ("n-box", 0)
        assert order.index(("n-1750", 2)) == order.index(("n-rep", 1)) + 1
        assert len(order) == len(topology.nodes)

    def test_children_and_clients(self, topology: Topology) -> None:
        assert {n.uid for n in topology.children("n-rep")} == {"n-1750", "n-phone"}
        assert {n.uid for n in topology.clients} == {"n-laptop", "n-phone", "n-tv"}
        assert topology.uplink_of("n-box") is None
        assert topology.uplink_of("gibt-es-nicht") is None
        assert topology.path_to_root("gibt-es-nicht") == ()


class TestStructureHash:
    def test_ignores_rates_and_clients(self, topology: Topology) -> None:
        observation = parse_mesh_observation(RAW)
        slower = MeshObservation(
            nodes=tuple(n for n in observation.nodes if n.uid != "n-laptop"),
            links=tuple(replace(link, cur_rate_rx_mbps=1.0) for link in observation.links),
        )
        assert build_topology(slower).structure_hash() == topology.structure_hash()

    def test_changes_when_uplink_changes(self, topology: Topology) -> None:
        observation = parse_mesh_observation(RAW)
        without_lan = MeshObservation(
            nodes=observation.nodes,
            links=tuple(link for link in observation.links if link.uid != "nl-2"),
        )
        rebuilt = build_topology(without_lan)
        uplink = rebuilt.uplink_of("n-7490")
        assert uplink is not None
        assert uplink.band is WifiBand.GHZ_2_4
        assert rebuilt.structure_hash() != topology.structure_hash()


class TestEdgeCases:
    def test_root_fallback_to_given_mac(self) -> None:
        mac = MacAddress.parse("60:B5:8D:00:00:01")
        observation = MeshObservation(
            nodes=(
                _node("a", model="FRITZ!Repeater 600", manufacturer="AVM"),
                _node("b", mac=mac, model="FRITZ!Box 7590", mesh_role=MeshRole.NONE),
            ),
            links=(_link("l", "a", "b"),),
        )
        topology = build_topology(observation, root_mac=mac)
        assert topology.root_uid == "b"
        assert topology.node("a").hops == 1  # type: ignore[union-attr]

    def test_root_fallback_to_first_router(self) -> None:
        observation = MeshObservation(
            nodes=(_node("c"), _node("r", model="FRITZ!Box 7530", manufacturer="AVM")),
            links=(),
        )
        topology = build_topology(observation)
        assert topology.root_uid == "r"
        assert topology.node("c").hops is None  # type: ignore[union-attr]
        assert list(topology.iter_tree())[-1][0].uid == "c"

    def test_without_any_router(self) -> None:
        topology = build_topology(MeshObservation(nodes=(_node("c"),), links=()))
        assert topology.root_uid is None
        assert topology.root is None
        assert [n.uid for n, _ in topology.iter_tree()] == ["c"]

    def test_clients_do_not_forward(self) -> None:
        observation = MeshObservation(
            nodes=(
                _node("m", model="FRITZ!Box 7590", mesh_role=MeshRole.MASTER, is_meshed=True),
                _node("c", name="Laptop"),
                _node(
                    "r",
                    model="FRITZ!Repeater 1200",
                    manufacturer="AVM",
                    mesh_role=MeshRole.REPEATER,
                    is_meshed=True,
                ),
            ),
            links=(_link("l1", "m", "c", Medium.WLAN), _link("l2", "c", "r")),
        )
        topology = build_topology(observation)
        assert topology.node("r").hops is None  # type: ignore[union-attr]
        unreachable_link = next(link for link in topology.links if link.uid == "l2")
        assert unreachable_link.source_uid == "c"

    def test_deduplicate_without_uid_and_prefers_richer_entry(self) -> None:
        poor = _link("", "a", "b", interface_1_uid="i1", interface_2_uid="i2")
        rich = _link(
            "",
            "b",
            "a",
            interface_1_uid="i2",
            interface_2_uid="i1",
            cur_rate_rx_mbps=10.0,
            max_rate_rx_mbps=100.0,
        )
        self_loop = _link("x", "a", "a")
        result = deduplicate_links([poor, rich, self_loop], known_uids=["a", "b"])
        assert result == [rich]

    def test_rate_ratio_without_values(self) -> None:
        observation = MeshObservation(
            nodes=(_node("m", model="FRITZ!Box", mesh_role=MeshRole.MASTER), _node("c")),
            links=(_link("l", "m", "c"),),
        )
        assert build_topology(observation).links[0].rate_ratio is None

    def test_ip_addresses_from_host_table(self) -> None:
        table = {MacAddress.parse("B6:FC:7D:00:00:02"): ipaddress.IPv4Address("192.168.178.26")}
        topology = build_topology(parse_mesh_observation(RAW, ip_by_mac=table))
        assert str(topology.node("n-rep").ip_address) == "192.168.178.26"  # type: ignore[union-attr]


class TestFiveGhzCapability:
    def _client(self, *modes: str, band: WifiBand | None = None) -> ObservedNode:
        from fmo.domain.models import ObservedInterface

        interface = ObservedInterface(
            uid="i", name="", medium=Medium.WLAN, band=band, opmode="STATION", phymodes=modes
        )
        return _node("c", interfaces=(interface,))

    @pytest.mark.parametrize(
        ("modes", "band", "expected"),
        [
            (("a", "n", "ac"), None, True),
            (("b", "g", "n"), None, False),
            (("b", "g", "n", "ax"), None, None),
            (("n",), WifiBand.GHZ_5, True),
            ((), None, None),
        ],
    )
    def test_from_phymodes(
        self, modes: tuple[str, ...], band: WifiBand | None, expected: bool | None
    ) -> None:
        from fmo.domain.topology.builder import supports_5ghz

        assert supports_5ghz(self._client(*modes, band=band), []) is expected

    def test_from_5ghz_link(self) -> None:
        from fmo.domain.topology.builder import supports_5ghz

        client = self._client("b", "g", "n")
        link_5 = _link("l", "m", "c", Medium.WLAN, band=WifiBand.GHZ_5)
        assert supports_5ghz(client, [link_5]) is True

    def test_radios_only_for_infrastructure(self, topology: Topology) -> None:
        assert topology.radios == ()  # synthetische Fixture ohne opmode
        raw = json.loads((FIXTURES / "meshlist_real_6690_fos825.json").read_text(encoding="utf-8"))
        real = build_topology(parse_mesh_observation(raw))
        assert len(real.access_points()) == 8
        assert {r.node_uid for r in real.radios} <= {n.uid for n in real.infrastructure}
