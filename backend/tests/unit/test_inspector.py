from __future__ import annotations

import ipaddress
import json
from typing import Any

import pytest
import requests
from fritzconnection.core.exceptions import (
    FritzActionError,
    FritzAuthorizationError,
    FritzServiceError,
)

from fmo.core.errors import DeviceAuthenticationError, DeviceUnreachableError
from fmo.domain.models import Credentials, DeviceType, DiscoverySource, MacAddress, MeshRole
from fmo.infrastructure.fritz.inspector import FritzConnectionInspector, combine_own_and_mesh
from tests.fakes import FIXTURES

BOX = ipaddress.IPv4Address("192.168.178.1")
CREDS = Credentials(username="fmo", password="richtig")
MESH = json.loads((FIXTURES / "meshlist.json").read_text(encoding="utf-8"))

DEVICE_INFO = {
    "NewManufacturerName": "AVM",
    "NewModelName": "FRITZ!Box 7590 AX",
    "NewDescription": "FRITZ!Box 7590 AX 256.07.57",
    "NewSerialNumber": "3CA62F0102AB",
    "NewSoftwareVersion": "256.07.57",
    "NewHardwareVersion": "FRITZ!Box 7590 AX",
}


class FakeConnection:
    def __init__(self, *, responses: dict[tuple[str, str], Any] | None = None, **kwargs: Any):
        self.kwargs = kwargs
        self.modelname = "FRITZ!Box 7590 AX"
        self.responses = responses or {
            ("DeviceInfo1", "GetInfo"): DEVICE_INFO,
            ("LANEthernetInterfaceConfig1", "GetInfo"): {"NewMACAddress": "3C:A6:2F:01:02:AB"},
        }
        self.calls: list[tuple[str, str]] = []

    def call_action(self, service: str, action: str, **arguments: Any) -> Any:
        self.calls.append((service, action))
        result = self.responses.get((service, action))
        if isinstance(result, Exception):
            raise result
        if result is None:
            raise FritzServiceError(f"{service} unbekannt")
        return result


class FakeHosts:
    def __init__(
        self,
        *,
        topology: Any = MESH,
        ips: dict[str, str] | None = None,
        host_attributes: Any = None,
        fc: Any = None,
    ) -> None:
        self.fc = fc
        self.topology = topology
        self.ips = ips if ips is not None else {"DC:39:6F:0A:0B:0C": "192.168.178.20"}
        self.host_attributes = host_attributes if host_attributes is not None else []
        self.specific_calls: list[str] = []

    def get_hosts_attributes(self) -> Any:
        if isinstance(self.host_attributes, Exception):
            raise self.host_attributes
        return self.host_attributes

    def get_mesh_topology(self) -> Any:
        if isinstance(self.topology, Exception):
            raise self.topology
        return self.topology

    def get_specific_host_entry(self, mac: str) -> dict[str, str]:
        self.specific_calls.append(mac)
        if mac not in self.ips:
            raise FritzActionError("unknown host")
        return {"NewIPAddress": self.ips[mac]}


def make_inspector(
    connection: FakeConnection | Exception | None = None, hosts: FakeHosts | None = None, **kw: Any
) -> tuple[FritzConnectionInspector, dict[str, Any]]:
    created: dict[str, Any] = {}

    def connection_factory(**kwargs: Any) -> FakeConnection:
        created["kwargs"] = kwargs
        if isinstance(connection, Exception):
            raise connection
        conn = connection or FakeConnection()
        created["connection"] = conn
        return conn

    def hosts_factory(fc: Any) -> FakeHosts:
        instance = hosts or FakeHosts()
        instance.fc = fc
        return instance

    inspector = FritzConnectionInspector(
        connection_factory=connection_factory, hosts_factory=hosts_factory, **kw
    )
    return inspector, created


def test_reads_own_device_and_mesh() -> None:
    inspector, created = make_inspector(timeout_s=7.0)
    devices = inspector.inspect(BOX, CREDS)

    assert created["kwargs"] == {
        "address": "192.168.178.1",
        "user": "fmo",
        "password": "richtig",
        "timeout": 7.0,
        "use_tls": False,
        "use_cache": False,
    }
    own = devices[0]
    assert own.ip_address == BOX
    assert own.mac == MacAddress.parse("3C:A6:2F:01:02:AB")
    assert own.model == "FRITZ!Box 7590 AX"
    assert own.firmware_version == "7.57"
    assert own.mesh_role is MeshRole.MASTER
    assert own.device_type is DeviceType.ROUTER
    assert own.sources == {DiscoverySource.TR064, DiscoverySource.MESH_LIST}

    by_mac = {str(d.mac): d for d in devices}
    assert len(devices) == 5
    repeater = by_mac["DC:39:6F:0A:0B:0C"]
    assert repeater.ip_address == ipaddress.IPv4Address("192.168.178.20")
    assert repeater.mesh_role is MeshRole.REPEATER
    assert by_mac["44:4E:6D:00:11:22"].ip_address is None


def test_only_read_only_actions_are_called() -> None:
    inspector, created = make_inspector()
    inspector.inspect(BOX, CREDS)
    assert set(created["connection"].calls) <= {
        ("DeviceInfo1", "GetInfo"),
        ("LANEthernetInterfaceConfig1", "GetInfo"),
    }


def test_ipv6_address_is_bracketed() -> None:
    inspector, created = make_inspector()
    inspector.inspect(ipaddress.IPv6Address("fe80::1"), CREDS)
    assert created["kwargs"]["address"] == "[fe80::1]"


def test_tls_option_is_passed() -> None:
    inspector, created = make_inspector(use_tls=True)
    inspector.inspect(BOX, CREDS)
    assert created["kwargs"]["use_tls"] is True


def test_mac_falls_back_to_serial_number() -> None:
    connection = FakeConnection(
        responses={
            ("DeviceInfo1", "GetInfo"): DEVICE_INFO,
            ("LANEthernetInterfaceConfig1", "GetInfo"): FritzServiceError("nicht vorhanden"),
        }
    )
    inspector, _ = make_inspector(connection, FakeHosts(topology=FritzActionError("kein Mesh")))
    devices = inspector.inspect(BOX, CREDS)
    assert len(devices) == 1
    assert devices[0].mac == MacAddress.parse("3C:A6:2F:01:02:AB")
    assert devices[0].mesh_role is MeshRole.UNKNOWN


@pytest.mark.parametrize(
    "error",
    [
        requests.ConnectionError("refused"),
        requests.Timeout("timeout"),
        OSError("no route"),
        FritzServiceError("kein TR-064"),
    ],
)
def test_connection_errors_map_to_unreachable(error: Exception) -> None:
    inspector, _ = make_inspector(error)
    with pytest.raises(DeviceUnreachableError) as exc_info:
        inspector.inspect(BOX, CREDS)
    assert exc_info.value.details["address"] == "192.168.178.1"


def test_authorization_error_on_connect() -> None:
    inspector, _ = make_inspector(FritzAuthorizationError("401"))
    with pytest.raises(DeviceAuthenticationError):
        inspector.inspect(BOX, CREDS)


def test_authorization_error_on_action() -> None:
    connection = FakeConnection(
        responses={("DeviceInfo1", "GetInfo"): FritzAuthorizationError("401")}
    )
    inspector, _ = make_inspector(connection)
    with pytest.raises(DeviceAuthenticationError):
        inspector.inspect(BOX, CREDS)


def test_request_error_on_action() -> None:
    connection = FakeConnection(responses={("DeviceInfo1", "GetInfo"): requests.Timeout()})
    inspector, _ = make_inspector(connection)
    with pytest.raises(DeviceUnreachableError):
        inspector.inspect(BOX, CREDS)


def test_authorization_error_on_mesh_list() -> None:
    inspector, _ = make_inspector(hosts=FakeHosts(topology=FritzAuthorizationError("401")))
    with pytest.raises(DeviceAuthenticationError):
        inspector.inspect(BOX, CREDS)


def test_malformed_mesh_list_is_ignored() -> None:
    inspector, _ = make_inspector(hosts=FakeHosts(topology={"unexpected": True}))
    devices = inspector.inspect(BOX, CREDS)
    assert len(devices) == 1


def test_invalid_host_ip_is_ignored() -> None:
    hosts = FakeHosts(ips={"DC:39:6F:0A:0B:0C": "8.8.8.8"})
    inspector, _ = make_inspector(hosts=hosts)
    devices = inspector.inspect(BOX, CREDS)
    repeater = next(d for d in devices if str(d.mac) == "DC:39:6F:0A:0B:0C")
    assert repeater.ip_address is None


def test_combine_without_own_mac_keeps_all_nodes() -> None:
    from fmo.domain.models import DiscoveredDevice

    own = DiscoveredDevice(ip_address=BOX)
    node = DiscoveredDevice(ip_address=None, mac=MacAddress.parse("3ca62f0102ab"))
    assert combine_own_and_mesh(own, [node]) == [own, node]


def _host(mac: str, ip: str, *, active: str = "1") -> dict[str, Any]:
    return {"Index": 1, "MACAddress": mac, "IPAddress": ip, "Active": active, "HostName": "x"}


def test_repeater_ip_found_via_uplink_mac_in_host_table() -> None:
    """Repeater steht in der Host-Tabelle nur unter der MAC seiner Uplink-Schnittstelle."""
    hosts = FakeHosts(
        ips={},
        host_attributes=[
            _host("DE:39:6F:0A:0B:0D", "192.168.178.47"),
            _host("44:4E:6D:00:11:22", "192.168.178.60"),
        ],
    )
    inspector, _ = make_inspector(hosts=hosts)
    by_mac = {str(d.mac): d for d in inspector.inspect(BOX, CREDS)}
    assert by_mac["DC:39:6F:0A:0B:0C"].ip_address == ipaddress.IPv4Address("192.168.178.47")
    assert by_mac["44:4E:6D:00:11:22"].ip_address == ipaddress.IPv4Address("192.168.178.60")
    # Repeater und Powerline wurden über die Host-Tabelle aufgelöst, ohne Einzelabfrage.
    assert "DC:39:6F:0A:0B:0C" not in hosts.specific_calls
    assert "44:4E:6D:00:11:22" not in hosts.specific_calls


def test_specific_host_entry_tries_all_interface_macs() -> None:
    hosts = FakeHosts(ips={"DC:39:6F:0A:0B:0E": "192.168.178.48"})
    inspector, _ = make_inspector(hosts=hosts)
    repeater = next(d for d in inspector.inspect(BOX, CREDS) if str(d.mac) == "DC:39:6F:0A:0B:0C")
    assert repeater.ip_address == ipaddress.IPv4Address("192.168.178.48")
    repeater_calls = [m for m in hosts.specific_calls if m.startswith(("DC:39", "DE:39"))]
    assert repeater_calls[:2] == ["DC:39:6F:0A:0B:0C", "DC:39:6F:0A:0B:0E"]


def test_host_table_unavailable_falls_back_to_single_lookup() -> None:
    hosts = FakeHosts(host_attributes=FritzActionError("kein Lua"))
    inspector, _ = make_inspector(hosts=hosts)
    repeater = next(d for d in inspector.inspect(BOX, CREDS) if str(d.mac) == "DC:39:6F:0A:0B:0C")
    assert repeater.ip_address == ipaddress.IPv4Address("192.168.178.20")


def test_host_table_prefers_active_entries_and_skips_invalid() -> None:
    from fmo.infrastructure.fritz.inspector import host_table_from_attributes

    table = host_table_from_attributes(
        [
            _host("AA:AA:AA:AA:AA:01", "192.168.178.10", active="0"),
            _host("AA:AA:AA:AA:AA:01", "192.168.178.11", active="1"),
            _host("AA:AA:AA:AA:AA:01", "192.168.178.12", active="0"),
            _host("AA:AA:AA:AA:AA:02", ""),
            _host("AA:AA:AA:AA:AA:03", "8.8.8.8"),
            _host("kein-mac", "192.168.178.13"),
            "kein-dict",
        ]
    )
    assert table == {MacAddress.parse("AA:AA:AA:AA:AA:01"): ipaddress.IPv4Address("192.168.178.11")}
    assert host_table_from_attributes(None) == {}


def test_node_mac_aliases() -> None:
    from fmo.infrastructure.fritz.meshlist import node_mac_aliases

    aliases = node_mac_aliases(MESH)
    repeater = MacAddress.parse("DC:39:6F:0A:0B:0C")
    assert aliases[repeater] == {
        repeater,
        MacAddress.parse("DE:39:6F:0A:0B:0D"),
        MacAddress.parse("DC:39:6F:0A:0B:0E"),
    }
    assert MacAddress.parse("A4:83:E7:12:34:56") in aliases  # auch Clients, schadet nicht
    assert node_mac_aliases({"nodes": "kaputt"}) == {}


TOPOLOGY_RAW = json.loads((FIXTURES / "meshlist_topology.json").read_text(encoding="utf-8"))
BOX_6690_INFO = {
    **DEVICE_INFO,
    "NewModelName": "FRITZ!Box 6690 Cable",
    "NewSoftwareVersion": "268.08.25",
}


def _topology_connection() -> FakeConnection:
    return FakeConnection(
        responses={
            ("DeviceInfo1", "GetInfo"): BOX_6690_INFO,
            ("LANEthernetInterfaceConfig1", "GetInfo"): {"NewMACAddress": "60:B5:8D:00:00:01"},
        }
    )


def test_read_topology_with_host_table() -> None:
    hosts = FakeHosts(
        topology=TOPOLOGY_RAW,
        host_attributes=[
            _host("B6:FC:7D:00:00:02", "192.168.178.26"),
            _host("A4:83:E7:00:00:01", "192.168.178.40"),
        ],
    )
    inspector, _ = make_inspector(_topology_connection(), hosts)
    reading = inspector.read_topology(BOX, CREDS)

    assert reading.mesh_available
    assert reading.device.mesh_role is MeshRole.MASTER
    assert reading.device.firmware_version == "8.25"
    ips = {n.uid: n.ip_address for n in reading.observation.nodes}
    assert ips["n-box"] == BOX  # eigene Adresse ergänzt
    assert str(ips["n-rep"]) == "192.168.178.26"  # über Uplink-MAC
    assert str(ips["n-laptop"]) == "192.168.178.40"
    assert len(reading.observation.links) == 19


def test_read_topology_without_mesh_list() -> None:
    inspector, _ = make_inspector(hosts=FakeHosts(topology=FritzActionError("kein Master")))
    reading = inspector.read_topology(BOX, CREDS)
    assert not reading.mesh_available
    assert len(reading.observation.nodes) == 1
    node = reading.observation.nodes[0]
    assert node.mac == MacAddress.parse("3C:A6:2F:01:02:AB")
    assert node.ip_address == BOX
    assert reading.observation.links == ()


def test_read_topology_with_unexpected_format() -> None:
    inspector, _ = make_inspector(hosts=FakeHosts(topology=["keine", "map"]))
    assert not inspector.read_topology(BOX, CREDS).mesh_available
    inspector, _ = make_inspector(hosts=FakeHosts(topology={"ohne": "nodes"}))
    assert not inspector.read_topology(BOX, CREDS).mesh_available


def test_read_raw_mesh_list() -> None:
    inspector, _ = make_inspector(hosts=FakeHosts(topology=TOPOLOGY_RAW))
    assert inspector.read_raw_mesh_list(BOX, CREDS) is TOPOLOGY_RAW
    inspector, _ = make_inspector(hosts=FakeHosts(topology=FritzActionError("nein")))
    with pytest.raises(DeviceUnreachableError, match="keine Mesh-Liste"):
        inspector.read_raw_mesh_list(BOX, CREDS)
