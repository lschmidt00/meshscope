"""Use Case: FRITZ!-Geräte im lokalen Netz finden (ohne Zugangsdaten).

Ablauf:

1. Netzwerkschnittstellen des PCs ermitteln (nur private IPv4-Netze).
2. Parallel: SSDP-M-SEARCH auf allen Schnittstellen und DNS-Auflösung von ``fritz.box``.
3. Optional: TCP-Probe auf Port 49000 im eigenen Subnetz – automatisch, wenn Schritt 2
   nichts gefunden hat (z. B. weil eine Firewall Multicast blockiert).
4. Für jeden Kandidaten die öffentliche Beschreibung ``tr64desc.xml`` laden; nur
   AVM-Geräte bleiben übrig. Modell, Firmware und (über die UDN bzw. den ARP-Cache) die
   MAC-Adresse sind damit ohne Anmeldung bekannt.

Die Mesh-Rolle ist erst mit Zugangsdaten verlässlich bestimmbar (siehe ``InspectDevice``).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from fmo.application.ports.discovery import (
    DescriptionPort,
    HostResolverPort,
    IPAddress,
    MacLookupPort,
    NetworkInterfacePort,
    PortProbePort,
    SsdpResponse,
    SsdpSearchPort,
)
from fmo.domain.discovery.classification import classify_device_type, is_avm_device, mac_from_udn
from fmo.domain.models import (
    DeviceDescription,
    DeviceType,
    DiscoveredDevice,
    DiscoverySource,
    MacAddress,
    NetworkInterface,
)
from fmo.domain.models.discovery import TR064_PORT

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[float, str], None]

_DESCRIPTION_CONCURRENCY = 16
_TYPE_ORDER = {
    DeviceType.ROUTER: 0,
    DeviceType.REPEATER: 1,
    DeviceType.POWERLINE: 2,
    DeviceType.UNKNOWN: 3,
}


class PortProbeMode(StrEnum):
    AUTO = "auto"
    """Nur wenn SSDP und DNS nichts gefunden haben."""
    ALWAYS = "always"
    NEVER = "never"


@dataclass(frozen=True, slots=True)
class DiscoveryOptions:
    ssdp_timeout_s: float = 3.0
    dns_timeout_s: float = 2.0
    description_timeout_s: float = 3.0
    port_probe: PortProbeMode = PortProbeMode.AUTO
    probe_timeout_s: float = 0.6
    max_probe_hosts: int = 1024
    hostnames: tuple[str, ...] = ("fritz.box",)


@dataclass(frozen=True, slots=True)
class DiscoveryReport:
    devices: tuple[DiscoveredDevice, ...]
    interfaces: tuple[NetworkInterface, ...]
    duration_s: float
    warnings: tuple[str, ...] = field(default_factory=tuple)


class DiscoverDevices:
    def __init__(
        self,
        *,
        interfaces: NetworkInterfacePort,
        ssdp: SsdpSearchPort,
        resolver: HostResolverPort,
        prober: PortProbePort,
        descriptions: DescriptionPort,
        mac_lookup: MacLookupPort,
    ) -> None:
        self._interfaces = interfaces
        self._ssdp = ssdp
        self._resolver = resolver
        self._prober = prober
        self._descriptions = descriptions
        self._mac_lookup = mac_lookup

    async def execute(
        self, options: DiscoveryOptions | None = None, progress: ProgressCallback | None = None
    ) -> DiscoveryReport:
        opts = options or DiscoveryOptions()
        report_progress = progress or (lambda _fraction, _message: None)
        started = time.monotonic()
        warnings: list[str] = []

        interfaces = tuple(await asyncio.to_thread(self._interfaces.list_ipv4_interfaces))
        if not interfaces:
            warnings.append(
                "Keine aktive Netzwerkschnittstelle mit privater IPv4-Adresse gefunden."
            )
        report_progress(0.1, f"{len(interfaces)} Netzwerkschnittstelle(n) gefunden")

        candidates: dict[IPAddress, set[DiscoverySource]] = {}
        await self._collect_ssdp_and_dns(interfaces, opts, candidates, warnings)
        report_progress(0.5, f"{len(candidates)} Kandidat(en) über SSDP/DNS")

        if opts.port_probe is PortProbeMode.ALWAYS or (
            opts.port_probe is PortProbeMode.AUTO and not candidates
        ):
            await self._probe_subnets(interfaces, opts, candidates, warnings)
        report_progress(0.7, f"Lade Gerätebeschreibungen von {len(candidates)} Kandidat(en)")

        devices = await self._describe(candidates, opts)
        report_progress(1.0, f"{len(devices)} FRITZ!-Gerät(e) erkannt")

        duration = round(time.monotonic() - started, 3)
        logger.info(
            "Geräteerkennung abgeschlossen",
            extra={"device_count": len(devices), "duration_s": duration},
        )
        return DiscoveryReport(
            devices=tuple(devices),
            interfaces=interfaces,
            duration_s=duration,
            warnings=tuple(warnings),
        )

    async def _collect_ssdp_and_dns(
        self,
        interfaces: tuple[NetworkInterface, ...],
        opts: DiscoveryOptions,
        candidates: dict[IPAddress, set[DiscoverySource]],
        warnings: list[str],
    ) -> None:
        ssdp_responses, resolved = await asyncio.gather(
            self._search_ssdp(interfaces, opts, warnings),
            self._resolve_hostnames(opts),
        )
        for response in _relevant_ssdp(ssdp_responses):
            candidates.setdefault(response.sender, set()).add(DiscoverySource.SSDP)
        for address in resolved:
            if address.is_private and not address.is_loopback:
                candidates.setdefault(address, set()).add(DiscoverySource.DNS)

    async def _search_ssdp(
        self,
        interfaces: tuple[NetworkInterface, ...],
        opts: DiscoveryOptions,
        warnings: list[str],
    ) -> list[SsdpResponse]:
        if not interfaces:
            return []
        try:
            return await self._ssdp.search(interfaces, opts.ssdp_timeout_s)
        except OSError as exc:
            logger.warning("SSDP-Suche fehlgeschlagen", exc_info=exc)
            warnings.append("SSDP-Suche fehlgeschlagen (Firewall oder Netzwerkfehler).")
            return []

    async def _resolve_hostnames(self, opts: DiscoveryOptions) -> list[ipaddress.IPv4Address]:
        results = await asyncio.gather(
            *(self._resolver.resolve(name, opts.dns_timeout_s) for name in opts.hostnames)
        )
        return [address for addresses in results for address in addresses]

    async def _probe_subnets(
        self,
        interfaces: tuple[NetworkInterface, ...],
        opts: DiscoveryOptions,
        candidates: dict[IPAddress, set[DiscoverySource]],
        warnings: list[str],
    ) -> None:
        targets: list[ipaddress.IPv4Address] = []
        for interface in interfaces:
            if interface.host_count > opts.max_probe_hosts:
                warnings.append(
                    f"Subnetz {interface.network} an {interface.name} ist für einen Port-Scan zu "
                    f"groß ({interface.host_count} Adressen, Limit {opts.max_probe_hosts})."
                )
                continue
            targets.extend(h for h in interface.network.hosts() if h != interface.address)
        if not targets:
            return
        try:
            found = await self._prober.probe(targets, TR064_PORT, opts.probe_timeout_s)
        except OSError as exc:
            logger.warning("Port-Scan fehlgeschlagen", exc_info=exc)
            warnings.append("Port-Scan im lokalen Subnetz fehlgeschlagen.")
            return
        for address in found:
            candidates.setdefault(address, set()).add(DiscoverySource.PORT_PROBE)

    async def _describe(
        self, candidates: dict[IPAddress, set[DiscoverySource]], opts: DiscoveryOptions
    ) -> list[DiscoveredDevice]:
        semaphore = asyncio.Semaphore(_DESCRIPTION_CONCURRENCY)

        async def describe_one(address: IPAddress) -> DiscoveredDevice | None:
            async with semaphore:
                description = await self._descriptions.fetch(address, opts.description_timeout_s)
            if description is None or not is_avm_device(
                description.manufacturer, description.model_name
            ):
                return None
            mac = mac_from_udn(description.udn)
            sources = {*candidates[address], DiscoverySource.DESCRIPTION}
            if mac is None:
                mac = await asyncio.to_thread(self._mac_lookup.lookup, address)
                if mac is not None:
                    sources.add(DiscoverySource.ARP_CACHE)
            return device_from_description(address, description, mac=mac, sources=sources)

        results = await asyncio.gather(*(describe_one(address) for address in candidates))
        return merge_devices(device for device in results if device is not None)


def device_from_description(
    address: IPAddress,
    description: DeviceDescription,
    *,
    mac: MacAddress | None = None,
    sources: Iterable[DiscoverySource] = (),
) -> DiscoveredDevice:
    return DiscoveredDevice(
        ip_address=address,
        mac=mac,
        model=description.model_name,
        friendly_name=description.friendly_name,
        manufacturer=description.manufacturer,
        firmware_version=description.firmware_version,
        hardware_version=description.hardware_code,
        serial_number=description.serial_number,
        udn=description.udn,
        device_type=classify_device_type(description.model_name, description.friendly_name),
        tr064_available=True,
        sources=frozenset(sources),
    )


def merge_devices(devices: Iterable[DiscoveredDevice]) -> list[DiscoveredDevice]:
    """Führt Beobachtungen desselben Geräts zusammen und sortiert (Router zuerst, dann IP)."""
    merged: dict[str, DiscoveredDevice] = {}
    for device in devices:
        key = device.identity
        merged[key] = merged[key].merge(device) if key in merged else device
    return sorted(merged.values(), key=_sort_key)


def _sort_key(device: DiscoveredDevice) -> tuple[int, int, int]:
    address = device.ip_address
    return (
        _TYPE_ORDER[device.device_type],
        address.version if address else 9,
        int(address) if address else 0,
    )


def _relevant_ssdp(responses: list[SsdpResponse]) -> Iterable[SsdpResponse]:
    """Filtert offensichtlich fremde UPnP-Geräte (Fernseher, NAS, …) vor dem HTTP-Abruf."""
    for response in responses:
        server = (response.server or "").upper()
        if "AVM" in server or f":{TR064_PORT}/" in response.location:
            yield response
