"""Fake-Adapter für hardwarefreie Tests (implementieren die Ports aus fmo.application.ports)."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fmo.application.ports.discovery import IPAddress, SsdpResponse
from fmo.application.ports.topology import TopologyReading
from fmo.composition import Adapters
from fmo.core.errors import DeviceAuthenticationError, NotFoundError
from fmo.domain.models import (
    Credentials,
    DeviceDescription,
    DiscoveredDevice,
    MacAddress,
    NetworkInterface,
)
from fmo.infrastructure.discovery.description import parse_tr64_description
from fmo.infrastructure.reporting.pdf import ReportLabPdfRenderer
from fmo.infrastructure.security.credential_store import InMemoryCredentialStore

FIXTURES = Path(__file__).parent / "fixtures"

BOX_IP = ipaddress.IPv4Address("192.168.178.1")
REPEATER_IP = ipaddress.IPv4Address("192.168.178.20")
TV_IP = ipaddress.IPv4Address("192.168.178.50")
LAN = NetworkInterface(
    name="Ethernet",
    address=ipaddress.IPv4Address("192.168.178.30"),
    network=ipaddress.IPv4Network("192.168.178.0/24"),
    mac=MacAddress.parse("00:11:22:33:44:55"),
)


def fixture_description(name: str) -> DeviceDescription:
    description = parse_tr64_description((FIXTURES / name).read_bytes())
    assert description is not None
    return description


class FixedClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.current = start or datetime(2026, 10, 31, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


@dataclass
class FakeInterfaces:
    interfaces: list[NetworkInterface] = field(default_factory=lambda: [LAN])

    def list_ipv4_interfaces(self) -> list[NetworkInterface]:
        return list(self.interfaces)


@dataclass
class FakeSsdp:
    responses: list[SsdpResponse] = field(default_factory=list)
    error: OSError | None = None
    calls: int = 0

    async def search(
        self, interfaces: Sequence[NetworkInterface], timeout_s: float
    ) -> list[SsdpResponse]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return list(self.responses)


@dataclass
class FakeResolver:
    table: dict[str, list[ipaddress.IPv4Address]] = field(default_factory=dict)

    async def resolve(self, hostname: str, timeout_s: float) -> list[ipaddress.IPv4Address]:
        return list(self.table.get(hostname, []))


@dataclass
class FakeProber:
    open_hosts: set[ipaddress.IPv4Address] = field(default_factory=set)
    error: OSError | None = None
    probed: list[ipaddress.IPv4Address] = field(default_factory=list)

    async def probe(
        self, addresses: Iterable[ipaddress.IPv4Address], port: int, timeout_s: float
    ) -> list[ipaddress.IPv4Address]:
        if self.error is not None:
            raise self.error
        self.probed = list(addresses)
        return sorted((a for a in self.probed if a in self.open_hosts), key=int)


@dataclass
class FakeDescriptions:
    by_ip: dict[IPAddress, DeviceDescription] = field(default_factory=dict)

    async def fetch(self, address: IPAddress, timeout_s: float) -> DeviceDescription | None:
        return self.by_ip.get(address)


@dataclass
class FakeMacLookup:
    table: dict[IPAddress, MacAddress] = field(default_factory=dict)

    def lookup(self, address: IPAddress) -> MacAddress | None:
        return self.table.get(address)


@dataclass
class FakeInspector:
    devices: list[DiscoveredDevice] = field(default_factory=list)
    password: str = "richtig"
    calls: list[tuple[IPAddress, Credentials]] = field(default_factory=list)
    error: Exception | None = None

    def inspect(self, address: IPAddress, credentials: Credentials) -> list[DiscoveredDevice]:
        self.calls.append((address, credentials))
        if self.error is not None:
            raise self.error
        if credentials.password != self.password:
            raise DeviceAuthenticationError
        return list(self.devices)


@dataclass
class FakeTopologyReader:
    reading: TopologyReading | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    password: str = "richtig"
    calls: list[IPAddress] = field(default_factory=list)

    def _check(self, address: IPAddress, credentials: Credentials) -> None:
        self.calls.append(address)
        if credentials.password != self.password:
            raise DeviceAuthenticationError

    def read_topology(self, address: IPAddress, credentials: Credentials) -> TopologyReading:
        self._check(address, credentials)
        assert self.reading is not None, "FakeTopologyReader ohne reading konfiguriert"
        return self.reading

    def read_raw_mesh_list(self, address: IPAddress, credentials: Credentials) -> dict[str, Any]:
        self._check(address, credentials)
        return self.raw


def ssdp_response(sender: ipaddress.IPv4Address, *, server: str = "AVM FRITZ!Box") -> SsdpResponse:
    return SsdpResponse(
        sender=sender,
        location=f"http://{sender}:49000/tr64desc.xml",
        search_target="urn:dslforum-org:device:InternetGatewayDevice:1",
        usn="uuid:x::urn:dslforum-org:device:InternetGatewayDevice:1",
        server=server,
    )


class InMemoryReportFiles:
    """Berichtsablage im Speicher (``ReportFileStorePort``)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def write(self, name: str, content: bytes) -> None:
        self.files[name] = content

    def read(self, name: str) -> bytes:
        if name not in self.files:
            raise NotFoundError("Die Berichtsdatei existiert nicht mehr.")
        return self.files[name]

    def delete(self, name: str) -> None:
        self.files.pop(name, None)


def fake_adapters(**overrides: object) -> Adapters:
    values: dict[str, object] = {
        "interfaces": FakeInterfaces(),
        "ssdp": FakeSsdp(),
        "resolver": FakeResolver(),
        "prober": FakeProber(),
        "descriptions": FakeDescriptions(),
        "mac_lookup": FakeMacLookup(),
        "inspector": FakeInspector(),
        "topology": FakeTopologyReader(),
        "credentials": InMemoryCredentialStore(),
        "clock": FixedClock(),
        "report_renderer": ReportLabPdfRenderer(tz=UTC, compress=False),
        "report_files": InMemoryReportFiles(),
    }
    values.update(overrides)
    return Adapters(**values)  # type: ignore[arg-type]
