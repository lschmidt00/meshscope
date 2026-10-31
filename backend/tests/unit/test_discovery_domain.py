from __future__ import annotations

import ipaddress

import pytest

from fmo.core.errors import ValidationError
from fmo.domain.discovery.classification import (
    classify_device_type,
    is_avm_device,
    mac_from_udn,
    mesh_role_from_mesh_list,
    normalize_firmware_version,
)
from fmo.domain.models import (
    Credentials,
    DeviceType,
    DiscoveredDevice,
    DiscoverySource,
    MacAddress,
    MeshRole,
    NetworkInterface,
    parse_lan_address,
)


@pytest.mark.parametrize(
    ("model", "friendly", "expected"),
    [
        ("FRITZ!Box 7590 AX", None, DeviceType.ROUTER),
        ("FRITZ!Box 6690 Cable", None, DeviceType.ROUTER),
        ("FRITZ!Repeater 6000", None, DeviceType.REPEATER),
        ("FRITZ!WLAN Repeater 310", None, DeviceType.REPEATER),
        ("FRITZ!Powerline 1260E", None, DeviceType.POWERLINE),
        ("FRITZ!Powerline 1260 WLAN Repeater Set", None, DeviceType.POWERLINE),
        (None, "FRITZ!Repeater 3000", DeviceType.REPEATER),
        ("", "", DeviceType.UNKNOWN),
        ("FRITZ!Smart Gateway", None, DeviceType.UNKNOWN),
    ],
)
def test_classify_device_type(
    model: str | None, friendly: str | None, expected: DeviceType
) -> None:
    assert classify_device_type(model, friendly) is expected


@pytest.mark.parametrize(
    ("manufacturer", "model", "expected"),
    [
        ("AVM", None, True),
        ("AVM Berlin", "x", True),
        (None, "FRITZ!Box 7530", True),
        ("Example", "SmartTV", False),
        ("AVMX", None, False),
        (None, None, False),
    ],
)
def test_is_avm_device(manufacturer: str | None, model: str | None, expected: bool) -> None:
    assert is_avm_device(manufacturer, model) is expected


@pytest.mark.parametrize(
    ("role", "meshed", "expected"),
    [
        ("master", True, MeshRole.MASTER),
        ("MASTER", False, MeshRole.MASTER),
        ("slave", True, MeshRole.REPEATER),
        ("slave", False, MeshRole.NONE),
        ("unknown", False, MeshRole.NONE),
        ("unknown", True, MeshRole.UNKNOWN),
        (None, True, MeshRole.UNKNOWN),
    ],
)
def test_mesh_role_mapping(role: str | None, meshed: bool, expected: MeshRole) -> None:
    assert mesh_role_from_mesh_list(role, is_meshed=meshed) is expected


def test_mac_from_udn() -> None:
    mac = mac_from_udn("uuid:739f2409-bccb-40e7-8e6c-3CA62F0102AB")
    assert mac == MacAddress.parse("3C:A6:2F:01:02:AB")
    assert mac_from_udn(None) is None
    assert mac_from_udn("uuid:kurz") is None
    assert mac_from_udn("uuid:00000000-0000-0000-0000-000000000000") is None
    assert mac_from_udn("uuid:00000000-0000-0000-0000-01005E0000FB") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("154.07.57", "7.57"),
        ("256.08.02-110001", "8.02"),
        ("7.57", "7.57"),
        ("07.56", "07.56"),
        ("  ", None),
        (None, None),
    ],
)
def test_normalize_firmware(raw: str | None, expected: str | None) -> None:
    assert normalize_firmware_version(raw) == expected


def test_discovered_device_identity_priority() -> None:
    ip = ipaddress.IPv4Address("192.168.178.1")
    assert DiscoveredDevice(ip_address=ip).identity == "ip:192.168.178.1"
    assert DiscoveredDevice(ip_address=ip, udn="UUID:ABC").identity == "udn:uuid:abc"
    with_mac = DiscoveredDevice(ip_address=ip, udn="x", mac=MacAddress.parse("3ca62f0102ab"))
    assert with_mac.identity == "mac:3C:A6:2F:01:02:AB"


def test_merge_prefers_known_and_newer_values() -> None:
    first = DiscoveredDevice(
        ip_address=ipaddress.IPv4Address("192.168.178.1"),
        model="FRITZ!Box 7590 AX",
        firmware_version="7.56",
        device_type=DeviceType.ROUTER,
        mesh_role=MeshRole.MASTER,
        tr064_available=True,
        sources=frozenset({DiscoverySource.SSDP}),
    )
    second = DiscoveredDevice(
        ip_address=None,
        mac=MacAddress.parse("3ca62f0102ab"),
        firmware_version="7.57",
        sources=frozenset({DiscoverySource.MESH_LIST}),
    )
    merged = first.merge(second)
    assert merged.ip_address == first.ip_address
    assert merged.mac == second.mac
    assert merged.model == "FRITZ!Box 7590 AX"
    assert merged.firmware_version == "7.57"
    assert merged.device_type is DeviceType.ROUTER
    assert merged.mesh_role is MeshRole.MASTER
    assert merged.tr064_available
    assert merged.sources == {DiscoverySource.SSDP, DiscoverySource.MESH_LIST}


@pytest.mark.parametrize("raw", ["192.168.178.1", "10.0.0.5", "172.16.0.1", "fe80::1", "fd00::1"])
def test_parse_lan_address_accepts_local(raw: str) -> None:
    assert str(parse_lan_address(f" {raw} ")) == raw


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("8.8.8.8", "nicht in einem lokalen Netz"),
        ("2001:4860:4860::8888", "nicht in einem lokalen Netz"),
        ("127.0.0.1", "kein Gerät im lokalen Netz"),
        ("224.0.0.1", "kein Gerät im lokalen Netz"),
        ("0.0.0.0", "kein Gerät im lokalen Netz"),  # noqa: S104
        ("fritz.box", "Ungültige IP-Adresse"),
    ],
)
def test_parse_lan_address_rejects(raw: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        parse_lan_address(raw)


def test_credentials_never_reveal_password() -> None:
    credentials = Credentials(username="admin", password="sehr-geheim")
    assert "sehr-geheim" not in repr(credentials)
    assert "sehr-geheim" not in str(credentials)
    with pytest.raises(ValidationError):
        Credentials(username="admin", password="")


def test_network_interface_host_count() -> None:
    interface = NetworkInterface(
        name="eth0",
        address=ipaddress.IPv4Address("192.168.178.30"),
        network=ipaddress.IPv4Network("192.168.178.0/24"),
    )
    assert interface.host_count == 254
    tiny = NetworkInterface(
        name="p2p",
        address=ipaddress.IPv4Address("10.0.0.1"),
        network=ipaddress.IPv4Network("10.0.0.1/32"),
    )
    assert tiny.host_count == 0
