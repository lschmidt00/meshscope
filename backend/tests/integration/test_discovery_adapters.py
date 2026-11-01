"""Echte Netzwerk-Adapter gegen lokale Testserver (kein Zugriff aufs reale LAN)."""

from __future__ import annotations

import asyncio
import ipaddress
import shutil
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from fmo.domain.models import NetworkInterface
from fmo.infrastructure.discovery import arp_cache as arp_module
from fmo.infrastructure.discovery import description as description_module
from fmo.infrastructure.discovery import ssdp as ssdp_module
from fmo.infrastructure.discovery.arp_cache import SystemMacLookup
from fmo.infrastructure.discovery.description import HttpDescriptionFetcher
from fmo.infrastructure.discovery.dns import AsyncHostResolver
from fmo.infrastructure.discovery.interfaces import PsutilInterfaceEnumerator
from fmo.infrastructure.discovery.port_probe import AsyncTcpProber
from fmo.infrastructure.discovery.ssdp import AsyncSsdpSearcher, _CollectorProtocol
from tests.fakes import FIXTURES

pytestmark = pytest.mark.anyio

LOCALHOST = ipaddress.IPv4Address("127.0.0.1")
Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


async def _start_server(handler: Handler) -> tuple[asyncio.Server, int]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, port


def _http_handler(status: str, body: bytes) -> Handler:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(
            f"HTTP/1.1 {status}\r\nContent-Type: text/xml\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    return handle


@pytest.fixture
async def http_server() -> AsyncIterator[Callable[[str, bytes], Awaitable[int]]]:
    servers: list[asyncio.Server] = []

    async def start(status: str, body: bytes) -> int:
        server, port = await _start_server(_http_handler(status, body))
        servers.append(server)
        return port

    yield start
    for server in servers:
        server.close()
        await server.wait_closed()


async def test_port_probe_finds_listening_port() -> None:
    async def handle(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()

    server, port = await _start_server(handle)
    try:
        closed = socket.socket()
        closed.bind(("127.0.0.2", 0))
        closed.close()
        found = await AsyncTcpProber(concurrency=4).probe(
            [LOCALHOST, ipaddress.IPv4Address("127.0.0.2")], port, timeout_s=1.0
        )
    finally:
        server.close()
        await server.wait_closed()
    assert found == [LOCALHOST]


async def test_description_fetcher_parses_fixture(
    http_server: Callable[[str, bytes], Awaitable[int]],
) -> None:
    port = await http_server("200 OK", (FIXTURES / "tr64desc_fritzbox_7590ax.xml").read_bytes())
    description = await HttpDescriptionFetcher(port=port).fetch(LOCALHOST, timeout_s=2.0)
    assert description is not None
    assert description.model_name == "FRITZ!Box 7590 AX"


async def test_description_fetcher_handles_errors(
    http_server: Callable[[str, bytes], Awaitable[int]],
) -> None:
    not_found = await http_server("404 Not Found", b"")
    assert await HttpDescriptionFetcher(port=not_found).fetch(LOCALHOST, 2.0) is None
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    unused_port = closed.getsockname()[1]
    closed.close()
    assert await HttpDescriptionFetcher(port=unused_port).fetch(LOCALHOST, 1.0) is None


async def test_description_fetcher_enforces_size_limit(
    http_server: Callable[[str, bytes], Awaitable[int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(description_module, "MAX_DESCRIPTION_BYTES", 100)
    port = await http_server("200 OK", b"<root>" + b"x" * 1000 + b"</root>")
    assert await HttpDescriptionFetcher(port=port).fetch(LOCALHOST, 2.0) is None


async def test_resolver_localhost_and_unknown() -> None:
    resolver = AsyncHostResolver()
    assert LOCALHOST in await resolver.resolve("localhost", 2.0)
    assert await resolver.resolve("gibt-es-nicht.invalid", 2.0) == []


async def test_ssdp_raises_when_no_socket_can_be_opened() -> None:
    foreign = NetworkInterface(
        name="fremd",
        address=ipaddress.IPv4Address("192.0.2.123"),  # TEST-NET-1, keinem Adapter zugeordnet
        network=ipaddress.IPv4Network("192.0.2.0/24"),
    )
    with pytest.raises(OSError, match="SSDP-Socket"):
        await AsyncSsdpSearcher().search([foreign], timeout_s=0.1)


async def test_ssdp_search_on_loopback_completes() -> None:
    loopback = NetworkInterface(
        name="lo", address=LOCALHOST, network=ipaddress.IPv4Network("127.0.0.0/8")
    )
    try:
        responses = await AsyncSsdpSearcher().search([loopback], timeout_s=0.1)
    except OSError as exc:  # pragma: no cover - abhängig von der Multicast-Konfiguration
        pytest.skip(f"Multicast auf Loopback nicht verfügbar: {exc}")
    assert isinstance(responses, list)


def test_ssdp_collector_parses_and_limits() -> None:
    sink: list = []  # type: ignore[type-arg]
    protocol = _CollectorProtocol(sink)
    payload = b"HTTP/1.1 200 OK\r\nLOCATION: http://192.168.178.1:49000/tr64desc.xml\r\n\r\n"
    protocol.datagram_received(payload, ("192.168.178.1", 1900))
    protocol.datagram_received(b"Unsinn", ("192.168.178.1", 1900))
    protocol.error_received(OSError("x"))
    assert len(sink) == 1


class _StuckTransport:
    """Transport, dessen ``close()`` wegen hängender Pakete nie abschließt."""

    def __init__(self, protocol: _CollectorProtocol) -> None:
        self.protocol = protocol
        self.closed = False
        self.aborted = False

    def close(self) -> None:
        self.closed = True

    def abort(self) -> None:
        self.aborted = True
        asyncio.get_running_loop().call_soon(self.protocol.connection_lost, None)


async def test_ssdp_close_aborts_stuck_transports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ssdp_module, "_CLOSE_TIMEOUT_S", 0.05)
    protocol = _CollectorProtocol([])
    transport = _StuckTransport(protocol)
    await ssdp_module._close_all([transport], [protocol])  # type: ignore[list-item]
    assert transport.closed
    assert transport.aborted
    assert protocol.closed.is_set()


async def test_ssdp_close_waits_for_connection_lost() -> None:
    protocol = _CollectorProtocol([])

    class Closing(_StuckTransport):
        def close(self) -> None:
            super().close()
            asyncio.get_running_loop().call_soon(self.protocol.connection_lost, None)

    transport = Closing(protocol)
    await ssdp_module._close_all([transport], [protocol])  # type: ignore[list-item]
    assert protocol.closed.is_set()
    assert not transport.aborted


def test_interface_enumerator_runs_on_this_machine() -> None:
    interfaces = PsutilInterfaceEnumerator().list_ipv4_interfaces()
    assert all(i.address.is_private and not i.address.is_loopback for i in interfaces)


def test_mac_lookup_reads_proc_net_arp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arp_file = tmp_path / "arp"
    arp_file.write_text(
        "IP address  HW type  Flags  HW address         Mask  Device\n"
        "192.168.178.1  0x1  0x2  3c:a6:2f:01:02:ab  *  eth0\n",
        encoding="ascii",
    )
    monkeypatch.setattr(arp_module, "PROC_NET_ARP", arp_file)
    monkeypatch.setattr(sys, "platform", "linux")
    lookup = SystemMacLookup()
    assert str(lookup.lookup(ipaddress.IPv4Address("192.168.178.1"))) == "3C:A6:2F:01:02:AB"
    assert lookup.lookup(ipaddress.IPv4Address("192.168.178.2")) is None
    assert lookup.lookup(ipaddress.IPv6Address("fe80::1")) is None


def test_mac_lookup_uses_arp_command_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(args)
        return subprocess.CompletedProcess(
            args, 0, stdout=b"  192.168.178.1   3c-a6-2f-01-02-ab   dynamisch\r\n"
        )

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(shutil, "which", lambda _name: "C:/Windows/System32/arp.exe")
    monkeypatch.setattr(subprocess, "run", fake_run)
    mac = SystemMacLookup().lookup(ipaddress.IPv4Address("192.168.178.1"))
    assert str(mac) == "3C:A6:2F:01:02:AB"
    assert calls == [["C:/Windows/System32/arp.exe", "-a", "192.168.178.1"]]


def test_mac_lookup_without_arp_command_or_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    assert SystemMacLookup().lookup(ipaddress.IPv4Address("192.168.178.1")) is None

    def failing_run(*_args: object, **_kwargs: object) -> None:
        raise subprocess.TimeoutExpired("arp", 2)

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/sbin/arp")
    monkeypatch.setattr(subprocess, "run", failing_run)
    assert SystemMacLookup().lookup(ipaddress.IPv4Address("192.168.178.1")) is None
