from __future__ import annotations

import ipaddress
import json
import socket
from types import SimpleNamespace

import psutil
import pytest

from fmo.core.errors import ValidationError
from fmo.domain.models import DeviceType, MacAddress, MeshRole
from fmo.infrastructure.discovery.arp_cache import parse_arp_output, parse_proc_net_arp
from fmo.infrastructure.discovery.description import description_url, parse_tr64_description
from fmo.infrastructure.discovery.interfaces import interfaces_from_psutil
from fmo.infrastructure.discovery.ssdp import build_msearch, parse_ssdp_response
from fmo.infrastructure.fritz.meshlist import parse_mesh_nodes
from tests.fakes import FIXTURES

IP = ipaddress.IPv4Address("192.168.178.1")


class TestTr64Description:
    def test_fritzbox(self) -> None:
        description = parse_tr64_description(
            (FIXTURES / "tr64desc_fritzbox_7590ax.xml").read_bytes()
        )
        assert description is not None
        assert description.model_name == "FRITZ!Box 7590 AX"
        assert description.manufacturer == "AVM"
        assert description.firmware_version == "7.57"
        assert description.firmware_display == "256.07.57"
        assert description.hardware_code == "256"
        assert description.udn == "uuid:739f2409-bccb-40e7-8e6c-3CA62F0102AB"

    def test_foreign_device_has_no_firmware(self) -> None:
        description = parse_tr64_description((FIXTURES / "tr64desc_foreign.xml").read_bytes())
        assert description is not None
        assert description.manufacturer == "Example Electronics"
        assert description.firmware_version is None

    @pytest.mark.parametrize(
        "xml",
        [
            b"",
            b"<not-closed>",
            b"<root><specVersion/></root>",
            # Entity-Expansion ("Billion Laughs") muss abgewiesen werden.
            b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
            b"<root><device><friendlyName>&b;</friendlyName></device></root>",
        ],
    )
    def test_invalid_or_malicious_documents(self, xml: bytes) -> None:
        assert parse_tr64_description(xml) is None

    def test_description_url(self) -> None:
        assert description_url(IP) == "http://192.168.178.1:49000/tr64desc.xml"
        assert description_url(ipaddress.IPv6Address("fe80::1")) == (
            "http://[fe80::1]:49000/tr64desc.xml"
        )


class TestSsdp:
    def test_build_msearch(self) -> None:
        message = build_msearch("upnp:rootdevice", 2).decode()
        assert message.startswith("M-SEARCH * HTTP/1.1\r\n")
        assert "ST: upnp:rootdevice\r\n" in message
        assert 'MAN: "ssdp:discover"' in message
        assert message.endswith("\r\n\r\n")

    def test_parse_valid_response(self) -> None:
        data = (
            b"HTTP/1.1 200 OK\r\n"
            b"LOCATION: http://192.168.178.1:49000/tr64desc.xml\r\n"
            b"SERVER: FRITZ!Box 7590 AX UPnP/1.0 AVM FRITZ!Box 7590 AX 256.07.57\r\n"
            b"ST: urn:dslforum-org:device:InternetGatewayDevice:1\r\n"
            b"USN: uuid:abc::urn:dslforum-org:device:InternetGatewayDevice:1\r\n\r\n"
        )
        response = parse_ssdp_response(data, "192.168.178.1")
        assert response is not None
        assert response.sender == IP
        assert response.location == "http://192.168.178.1:49000/tr64desc.xml"
        assert response.server is not None
        assert "AVM" in response.server
        assert response.search_target == "urn:dslforum-org:device:InternetGatewayDevice:1"

    @pytest.mark.parametrize(
        ("data", "sender"),
        [
            (b"NOTIFY * HTTP/1.1\r\nLOCATION: http://x/\r\n\r\n", "192.168.178.1"),
            (b"HTTP/1.1 200 OK\r\nSERVER: x\r\n\r\n", "192.168.178.1"),
            (b"HTTP/1.1 200 OK\r\nLOCATION: file:///etc/passwd\r\n\r\n", "192.168.178.1"),
            (b"HTTP/1.1 200 OK\r\nLOCATION: http://x/\r\n\r\n", "kein-ip"),
        ],
    )
    def test_parse_rejects_invalid(self, data: bytes, sender: str) -> None:
        assert parse_ssdp_response(data, sender) is None

    def test_parse_accepts_lf_only(self) -> None:
        data = b"HTTP/1.1 200 OK\nLocation: http://192.168.178.1:49000/tr64desc.xml\n\n"
        assert parse_ssdp_response(data, "192.168.178.1") is not None


class TestArpCache:
    def test_proc_net_arp(self) -> None:
        content = (
            "IP address       HW type     Flags       HW address            Mask     Device\n"
            "192.168.178.1    0x1         0x2         3c:a6:2f:01:02:ab     *        eth0\n"
            "192.168.178.9    0x1         0x0         00:00:00:00:00:00     *        eth0\n"
        )
        assert parse_proc_net_arp(content, IP) == MacAddress.parse("3c:a6:2f:01:02:ab")
        assert parse_proc_net_arp(content, ipaddress.IPv4Address("192.168.178.9")) is None
        assert parse_proc_net_arp(content, ipaddress.IPv4Address("192.168.178.2")) is None

    def test_windows_arp_output(self) -> None:
        output = (
            "\r\nSchnittstelle: 192.168.178.30 --- 0x7\r\n"
            "  Internetadresse       Physische Adresse     Typ\r\n"
            "  192.168.178.1         3c-a6-2f-01-02-ab     dynamisch\r\n"
            "  192.168.178.10        aa-bb-cc-dd-ee-ff     dynamisch\r\n"
        )
        assert parse_arp_output(output, IP) == MacAddress.parse("3C:A6:2F:01:02:AB")

    def test_macos_arp_output_without_leading_zeros(self) -> None:
        output = "? (192.168.178.1) at 3c:a6:2f:1:2:ab on en0 ifscope [ethernet]\n"
        assert parse_arp_output(output, IP) == MacAddress.parse("3C:A6:2F:01:02:AB")

    def test_no_entry(self) -> None:
        assert parse_arp_output("192.168.178.1 (192.168.178.1) -- no entry\n", IP) is None
        assert parse_arp_output("192.168.178.11  aa-bb-cc-dd-ee-ff\n", IP) is None


def _addr(family: int, address: str, netmask: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(family=family, address=address, netmask=netmask)


class TestInterfaces:
    def test_filters_and_maps(self) -> None:
        addrs = {
            "Ethernet": [
                _addr(psutil.AF_LINK, "00-11-22-33-44-55"),
                _addr(socket.AF_INET, "192.168.178.30", "255.255.255.0"),
                _addr(socket.AF_INET6, "fe80::1"),
            ],
            "WLAN": [_addr(socket.AF_INET, "10.10.0.7", None)],
            "vEthernet (WSL)": [_addr(socket.AF_INET, "172.20.0.1", "255.255.240.0")],
            "lo": [_addr(socket.AF_INET, "127.0.0.1", "255.0.0.0")],
            "Mobilfunk": [_addr(socket.AF_INET, "100.64.0.5", "255.192.0.0")],
            "APIPA": [_addr(socket.AF_INET, "169.254.10.10", "255.255.0.0")],
            "Getrennt": [_addr(socket.AF_INET, "192.168.1.5", "255.255.255.0")],
            "Kaputt": [_addr(socket.AF_INET, "nicht-ip", "255.255.255.0")],
            "Maske": [_addr(socket.AF_INET, "192.168.2.5", "999.0.0.0")],
        }
        stats = {"Getrennt": SimpleNamespace(isup=False), "Ethernet": SimpleNamespace(isup=True)}
        result = interfaces_from_psutil(addrs, stats)
        names = [i.name for i in result]
        assert names == ["Ethernet", "Maske", "WLAN"]
        ethernet = result[0]
        assert str(ethernet.network) == "192.168.178.0/24"
        assert ethernet.mac == MacAddress.parse("00:11:22:33:44:55")
        assert str(result[2].network) == "10.10.0.0/24"  # fehlende Netzmaske → /24
        assert str(result[1].network) == "192.168.2.0/24"

    def test_invalid_link_address_ignored(self) -> None:
        addrs = {
            "eth0": [
                _addr(psutil.AF_LINK, "kein-mac"),
                _addr(socket.AF_INET, "192.168.0.2", "255.255.255.0"),
            ]
        }
        assert interfaces_from_psutil(addrs, {})[0].mac is None


class TestMeshList:
    def test_parses_avm_nodes_only(self) -> None:
        topology = json.loads((FIXTURES / "meshlist.json").read_text(encoding="utf-8"))
        nodes = {str(n.mac): n for n in parse_mesh_nodes(topology)}
        assert set(nodes) == {
            "3C:A6:2F:01:02:AB",
            "DC:39:6F:0A:0B:0C",
            "44:4E:6D:00:11:22",
            "E0:28:6D:33:44:55",
            "C0:25:06:66:77:88",
        }
        master = nodes["3C:A6:2F:01:02:AB"]
        assert master.mesh_role is MeshRole.MASTER
        assert master.device_type is DeviceType.ROUTER
        assert master.firmware_version == "7.57"
        assert nodes["DC:39:6F:0A:0B:0C"].mesh_role is MeshRole.REPEATER
        assert nodes["DC:39:6F:0A:0B:0C"].device_type is DeviceType.REPEATER
        assert nodes["44:4E:6D:00:11:22"].device_type is DeviceType.POWERLINE
        box_as_repeater = nodes["E0:28:6D:33:44:55"]
        assert box_as_repeater.device_type is DeviceType.ROUTER
        assert box_as_repeater.mesh_role is MeshRole.REPEATER
        old = nodes["C0:25:06:66:77:88"]
        assert old.mesh_role is MeshRole.NONE
        assert old.firmware_version is None

    def test_missing_nodes_field(self) -> None:
        with pytest.raises(ValidationError):
            parse_mesh_nodes({"schema_version": "1"})
