"""SSDP-Suche (UPnP Discovery) nach TR-064-fähigen Geräten.

Pro Schnittstelle wird ein eigener UDP-Socket an deren Adresse gebunden und die
Multicast-Schnittstelle explizit gesetzt. Ohne das würde Windows M-SEARCH nur über die
Standardroute senden – auf PCs mit VPN oder mehreren Adaptern bliebe die FRITZ!Box stumm.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from collections.abc import Sequence
from typing import Final
from urllib.parse import urlsplit

from fmo.application.ports.discovery import SsdpResponse
from fmo.domain.models import NetworkInterface

logger = logging.getLogger(__name__)

SSDP_ADDRESS: Final = "239.255.255.250"
SSDP_PORT: Final = 1900
SEARCH_TARGETS: Final = (
    "urn:dslforum-org:device:InternetGatewayDevice:1",
    "upnp:rootdevice",
)
_SEND_REPEATS: Final = 2
_CLOSE_TIMEOUT_S: Final = 1.0
_MAX_RESPONSES: Final = 512


def build_msearch(search_target: str, mx: int) -> bytes:
    return (
        "M-SEARCH * HTTP/1.1\r\n"
        f"HOST: {SSDP_ADDRESS}:{SSDP_PORT}\r\n"
        'MAN: "ssdp:discover"\r\n'
        f"MX: {mx}\r\n"
        f"ST: {search_target}\r\n"
        "\r\n"
    ).encode("ascii")


def parse_ssdp_response(data: bytes, sender: str) -> SsdpResponse | None:
    """Parst eine SSDP-Unicast-Antwort; ``None`` bei ungültigen oder unvollständigen Daten."""
    try:
        text = data.decode("utf-8", errors="replace")
        sender_ip = ipaddress.IPv4Address(sender)
    except ValueError:
        return None
    lines = text.split("\r\n") if "\r\n" in text else text.split("\n")
    if not lines or not lines[0].upper().startswith("HTTP/1.1 200"):
        return None
    headers: dict[str, str] = {}
    for line in lines[1:]:
        key, sep, value = line.partition(":")
        if sep:
            headers[key.strip().lower()] = value.strip()
    location = headers.get("location")
    if not location or urlsplit(location).scheme not in {"http", "https"}:
        return None
    return SsdpResponse(
        sender=sender_ip,
        location=location,
        search_target=headers.get("st"),
        usn=headers.get("usn"),
        server=headers.get("server"),
    )


class _CollectorProtocol(asyncio.DatagramProtocol):
    def __init__(self, sink: list[SsdpResponse]) -> None:
        self._sink = sink
        self.closed = asyncio.Event()

    def connection_lost(self, exc: Exception | None) -> None:
        self.closed.set()

    def datagram_received(self, data: bytes, addr: tuple[str | int, ...]) -> None:
        if len(self._sink) >= _MAX_RESPONSES:
            return
        response = parse_ssdp_response(data, str(addr[0]))
        if response is not None:
            self._sink.append(response)

    def error_received(self, exc: Exception) -> None:
        logger.debug("SSDP-Socketfehler: %r", exc)


class AsyncSsdpSearcher:
    """Implementiert ``SsdpSearchPort``."""

    def __init__(self, *, multicast_ttl: int = 2) -> None:
        self._ttl = multicast_ttl

    async def search(
        self, interfaces: Sequence[NetworkInterface], timeout_s: float
    ) -> list[SsdpResponse]:
        loop = asyncio.get_running_loop()
        responses: list[SsdpResponse] = []
        transports: list[asyncio.DatagramTransport] = []
        protocols: list[_CollectorProtocol] = []
        mx = max(1, min(int(timeout_s), 5))
        try:
            for interface in interfaces:
                try:
                    sock = self._open_socket(interface)
                except OSError as exc:
                    logger.warning("SSDP-Socket für %s nicht verfügbar: %s", interface.name, exc)
                    continue
                transport, protocol = await loop.create_datagram_endpoint(
                    lambda: _CollectorProtocol(responses), sock=sock
                )
                transports.append(transport)
                protocols.append(protocol)
            if not transports:
                msg = "Auf keiner Schnittstelle konnte ein SSDP-Socket geöffnet werden."
                raise OSError(msg)
            for repeat in range(_SEND_REPEATS):
                for transport in transports:
                    for target in SEARCH_TARGETS:
                        transport.sendto(build_msearch(target, mx), (SSDP_ADDRESS, SSDP_PORT))
                if repeat + 1 < _SEND_REPEATS:
                    await asyncio.sleep(0.25)
            await asyncio.sleep(timeout_s)
        finally:
            await _close_all(transports, protocols)
        return _deduplicate(responses)

    def _open_socket(self, interface: NetworkInterface) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setblocking(False)
            sock.bind((str(interface.address), 0))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, self._ttl)
            sock.setsockopt(
                socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(str(interface.address))
            )
        except OSError:
            sock.close()
            raise
        return sock


async def _close_all(
    transports: Sequence[asyncio.DatagramTransport], protocols: Sequence[_CollectorProtocol]
) -> None:
    """Schließt alle Sockets zuverlässig.

    ``close()`` wartet, bis gepufferte Pakete gesendet sind, und gibt den Socket erst danach
    frei. Unter Windows (Proactor-Ereignisschleife) können Multicast-Pakete hängen bleiben;
    dann bliebe der Socket offen. Daher kurz warten und notfalls hart abbrechen.
    """
    for transport in transports:
        transport.close()
    pending = [p.closed.wait() for p in protocols]
    try:
        await asyncio.wait_for(asyncio.gather(*pending), _CLOSE_TIMEOUT_S)
    except TimeoutError:
        logger.debug("SSDP-Sockets schließen nicht rechtzeitig – breche ab")
        for transport in transports:
            transport.abort()
        await asyncio.sleep(0)  # connection_lost ausführen lassen (gibt den Socket frei)


def _deduplicate(responses: list[SsdpResponse]) -> list[SsdpResponse]:
    seen: set[tuple[ipaddress.IPv4Address, str]] = set()
    unique: list[SsdpResponse] = []
    for response in responses:
        key = (response.sender, response.location)
        if key not in seen:
            seen.add(key)
            unique.append(response)
    return unique
