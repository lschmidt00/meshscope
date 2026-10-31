"""TCP-Port-Probe im lokalen Subnetz (Fallback ohne Npcap/Administratorrechte)."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
from collections.abc import Iterable


class AsyncTcpProber:
    """Implementiert ``PortProbePort`` mit begrenzter Parallelität."""

    def __init__(self, *, concurrency: int = 128) -> None:
        self._concurrency = concurrency

    async def probe(
        self, addresses: Iterable[ipaddress.IPv4Address], port: int, timeout_s: float
    ) -> list[ipaddress.IPv4Address]:
        semaphore = asyncio.Semaphore(self._concurrency)

        async def try_connect(address: ipaddress.IPv4Address) -> ipaddress.IPv4Address | None:
            async with semaphore:
                try:
                    _, writer = await asyncio.wait_for(
                        asyncio.open_connection(str(address), port), timeout=timeout_s
                    )
                except (OSError, TimeoutError):
                    return None
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()
                return address

        results = await asyncio.gather(*(try_connect(address) for address in addresses))
        return sorted((address for address in results if address is not None), key=int)
