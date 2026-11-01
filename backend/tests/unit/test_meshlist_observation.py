from __future__ import annotations

import json

import pytest

from fmo.core.errors import ValidationError
from fmo.domain.models import Medium, MeshRole, PlacementHint, WifiBand
from fmo.infrastructure.fritz.anonymize import anonymize_mesh_list
from fmo.infrastructure.fritz.meshlist import (
    band_from_interface,
    channel_width_mhz,
    medium_from_type,
    node_ipv4,
    parse_mesh_observation,
    placement_hint,
    rate_mbps,
    signal_dbm_from_rcpi,
)
from tests.fakes import FIXTURES

RAW = json.loads((FIXTURES / "meshlist_topology.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("LAN", Medium.LAN),
        ("wlan", Medium.WLAN),
        ("PLC", Medium.PLC),
        ("DECT", Medium.UNKNOWN),
        (None, Medium.UNKNOWN),
        ("Ethernet", Medium.LAN),
        ("Powerline", Medium.PLC),
    ],
)
def test_medium_from_type(raw: str | None, expected: Medium) -> None:
    assert medium_from_type(raw) is expected


@pytest.mark.parametrize(
    ("name", "channel", "expected"),
    [
        ("AP:2G:0", None, WifiBand.GHZ_2_4),
        ("UPLINK:5G:0", None, WifiBand.GHZ_5),
        ("AP:6G:0", None, WifiBand.GHZ_6),
        ("WLAN", 11, WifiBand.GHZ_2_4),
        ("WLAN", 100, WifiBand.GHZ_5),
        ("WLAN", True, None),
        ("LAN:12G", None, None),
        (None, None, None),
    ],
)
def test_band_from_interface(name: str | None, channel: object, expected: WifiBand | None) -> None:
    assert band_from_interface(name, channel) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (866000, 866.0),
        (0, 0.0),
        (1201000, 1201.0),
        (-1, None),
        (None, None),
        ("1", None),
        (True, None),
    ],
)
def test_rate_mbps(raw: object, expected: float | None) -> None:
    assert rate_mbps(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (104, -58),
        (0, -110),
        (220, 0),
        (221, None),
        (255, None),
        (-61, -61),
        (-200, None),
        (None, None),
        (False, None),
    ],
)
def test_rcpi_conversion(raw: object, expected: int | None) -> None:
    assert signal_dbm_from_rcpi(raw) == expected


def test_parse_observation_counts_and_fields() -> None:
    observation = parse_mesh_observation(RAW)
    assert len(observation.nodes) == 9
    assert len(observation.links) == 19  # inkl. Duplikaten, getrennter und verwaister Einträge
    box = next(n for n in observation.nodes if n.uid == "n-box")
    assert box.mesh_role is MeshRole.MASTER
    assert {i.name for i in box.interfaces} == {"LAN:1", "AP:5G:0", "AP:2G:0"}
    office = next(n for n in observation.nodes if n.uid == "n-7490")
    assert office.firmware_version == "07.62"
    disconnected = [link for link in observation.links if not link.connected]
    assert {link.uid for link in disconnected} == {"nl-9"}


def test_parse_skips_broken_entries() -> None:
    raw = {
        "nodes": [
            {"device_name": "ohne uid"},
            "kein dict",
            {
                "uid": "n-1",
                "node_interfaces": [
                    {"name": "ohne uid"},
                    {
                        "uid": "i-1",
                        "type": "LAN",
                        "node_links": [{"uid": "l", "node_1_uid": "n-1"}],
                    },
                ],
            },
        ]
    }
    observation = parse_mesh_observation(raw)
    assert [n.uid for n in observation.nodes] == ["n-1"]
    assert observation.links == ()


def test_link_medium_falls_back_to_interface_type() -> None:
    raw = {
        "nodes": [
            {
                "uid": "a",
                "node_interfaces": [
                    {
                        "uid": "ia",
                        "name": "AP:5G:0",
                        "type": "WLAN",
                        "node_links": [
                            {
                                "uid": "l",
                                "node_1_uid": "a",
                                "node_2_uid": "b",
                                "node_interface_1_uid": "ia",
                                "node_interface_2_uid": "ib",
                            }
                        ],
                    }
                ],
            },
            {"uid": "b", "node_interfaces": []},
        ]
    }
    link = parse_mesh_observation(raw).links[0]
    assert link.medium is Medium.WLAN
    assert link.band is WifiBand.GHZ_5


def test_parse_requires_nodes() -> None:
    with pytest.raises(ValidationError):
        parse_mesh_observation({})


class TestAnonymizer:
    def test_removes_identifying_data_and_keeps_structure(self) -> None:
        raw = json.loads(json.dumps(RAW))
        raw["nodes"][0]["node_interfaces"][0]["ip"] = "192.168.178.1"
        raw["nodes"][0]["hostname"] = "mein-router"
        raw["nodes"][0]["device_mac_address"] = "60:b5:8d:d2:dd:5a"
        raw["nodes"][0]["node_interfaces"][0]["mac_address"] = "60-B5-8D-D2-DD-5A"
        raw["nodes"][0]["node_interfaces"][1]["name"] = "Wohnzimmer AP"
        result = anonymize_mesh_list(raw)
        text = json.dumps(result)
        for secret in [
            "60:B5:8D:D2:DD:5A",
            "60:b5:8d:d2:dd:5a",
            "60-B5-8D-D2-DD-5A",
            "MeinWLAN",
            "Laptop",
            "Repeater-Flur",
            "Fernseher",
            '192.168.178.1"',
            "mein-router",
            "Wohnzimmer AP",
        ]:
            assert secret not in text, secret
        assert len(result["nodes"]) == len(RAW["nodes"])
        box = result["nodes"][0]
        assert box["device_name"] == "FRITZ!Box 6690 Cable"
        assert box["device_mac_address"].startswith("60:B5:8D:")
        assert box["device_firmware_version"] == "8.25"
        assert result["nodes"][6]["device_name"] == "client-1"
        assert result["nodes"][8]["device_name"] == "client-3"
        link = box["node_interfaces"][1]["node_links"][0]
        assert link["cur_data_rate_rx"] == 866000
        assert box["node_interfaces"][0]["name"] == "LAN:1"
        assert box["node_interfaces"][1]["ssid"] == "SSID-1"

    def test_mapping_is_consistent(self) -> None:
        raw = json.loads(json.dumps(RAW))
        raw["nodes"][0]["device_mac_address"] = "60:b5:8d:d2:dd:5a"
        raw["nodes"][0]["node_interfaces"][0]["mac_address"] = "60-B5-8D-D2-DD-5A"
        result = anonymize_mesh_list(raw)
        box = result["nodes"][0]
        lan = box["node_interfaces"][0]
        assert lan["mac_address"] == box["device_mac_address"] == "60:B5:8D:00:00:01"
        observation = parse_mesh_observation(result)
        assert len(observation.links) == len(parse_mesh_observation(RAW).links)

    def test_ipv6_and_original_untouched(self) -> None:
        raw = {"nodes": [], "addresses": ["fe80::1", "fe80::1", "kein-ip", "1.2.3"]}
        result = anonymize_mesh_list(raw)
        assert result["addresses"][0] == result["addresses"][1] == "fd00::1"
        assert result["addresses"][2:] == ["kein-ip", "1.2.3"]
        assert raw["addresses"][0] == "fe80::1"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ok", PlacementHint.OK),
        ("TOO_FAR", PlacementHint.TOO_FAR),
        (" too_close ", PlacementHint.TOO_CLOSE),
        ("unknown", None),
        (None, None),
        (1, None),
    ],
)
def test_placement_hint(raw: object, expected: PlacementHint | None) -> None:
    assert placement_hint(raw) is expected


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        ({"channel_width": "80 MHz"}, 80),
        ({"channel_width": "80+80 MHz"}, 80),
        ({"channel_width": "20MHz"}, 20),
        ({"channel_width": None}, None),
        ("80 MHz", None),
        (None, None),
    ],
)
def test_channel_width(info: object, expected: int | None) -> None:
    assert channel_width_mhz(info) == expected


def test_node_ipv4_prefers_management_and_skips_link_local_and_guest() -> None:
    node = {
        "ip_addresses": [
            {"version": "V4", "value": "169.254.1.1/16", "attributes": ["LINK_LOCAL", "AUTO_IP"]},
            {"version": "V4", "value": "192.168.179.1/24", "attributes": ["GUEST"]},
            {"version": "V4", "value": "192.168.178.50/24", "attributes": ["NEIGHBOUR_LIST"]},
            {"version": "V4", "value": "192.168.178.1/24", "attributes": ["MANAGEMENT"]},
            {"version": "V6", "value": "fd00::1/64", "attributes": ["MANAGEMENT"]},
            {"version": "V4", "value": "8.8.8.8/32", "attributes": ["MANAGEMENT"]},
            {"version": "V4", "value": 5},
        ]
    }
    assert str(node_ipv4(node)) == "192.168.178.1"
    assert node_ipv4({}) is None
    assert node_ipv4({"ip_addresses": [{"version": "V4", "value": "192.168.178.9/24"}]}) is not None


def test_anonymizer_handles_prefixed_addresses_and_identifiers() -> None:
    raw = {
        "nodes": [
            {
                "device_model": "FRITZ!Box 6690 Cable",
                "device_manufacturer": "AVM",
                "device_name": "fritz.box",
                "device_name_lldp": "fritz.box",
                "device_vendor_class_id": "dhcpcd-6.8.2:Linux-4.4.22+",
                "ip_addresses": [
                    {"version": "V4", "value": "192.168.178.1/24"},
                    {"version": "V6", "value": "2a02:8070:8882:7600:62b5:8dff:fed2:dd5a/64"},
                    {"version": "V6", "value": "2a02:8070:8882:7600:62b5:8dff:fed2:dd5a"},
                ],
            }
        ]
    }
    result = anonymize_mesh_list(raw)
    text = json.dumps(result)
    for secret in ["2a02", "8dff:fe", "fritz.box", "dhcpcd", "192.168.178.1/"]:
        assert secret not in text, secret
    addresses = [entry["value"] for entry in result["nodes"][0]["ip_addresses"]]
    assert addresses[0].endswith("/24")
    assert addresses[1] == f"{addresses[2]}/64"  # gleiche Adresse → gleicher Ersatz
