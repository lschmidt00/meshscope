"""Namensauflösung (z. B. ``fritz.box``) über den Resolver des Betriebssystems."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket

logger = logging.getLogger(__name__)


class AsyncHostResolver:
    """Implementiert ``HostResolverPort``."""

    async def resolve(self, hostname: str, timeout_s: float) -> list[ipaddress.IPv4Address]:
        loop = asyncio.get_running_loop()
        try:
            infos = await asyncio.wait_for(
                loop.getaddrinfo(hostname, None, family=socket.AF_INET, type=socket.SOCK_STREAM),
                timeout=timeout_s,
            )
        except (OSError, TimeoutError) as exc:
            logger.debug("Auflösung von %s fehlgeschlagen: %r", hostname, exc)
            return []
        addresses: list[ipaddress.IPv4Address] = []
        for *_, sockaddr in infos:
            try:
                address = ipaddress.IPv4Address(sockaddr[0])
            except ValueError:
                continue
            if address not in addresses:
                addresses.append(address)
        return addresses
