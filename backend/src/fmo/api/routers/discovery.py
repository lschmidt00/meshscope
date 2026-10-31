"""Endpunkte der Geräteerkennung."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from fastapi import APIRouter, Response, status

from fmo.api.container import ServicesDep
from fmo.api.schemas.discovery import (
    DeviceAccessRequest,
    DiscoveredDeviceRead,
    DiscoveryResultRead,
    DiscoveryScanRequest,
    JobRead,
)
from fmo.application.jobs import ProgressReporter
from fmo.domain.models import Credentials, parse_lan_address

router = APIRouter(prefix="/discovery", tags=["discovery"])

DISCOVERY_JOB = "discovery"


@router.post(
    "/scans",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobRead,
    summary="Netzwerkscan nach FRITZ!-Geräten starten",
    description="Startet einen Hintergrund-Job. Läuft bereits ein Scan, wird dieser "
    "zurückgegeben. Fortschritt und Ergebnis über `GET /jobs/{job_id}`.",
)
async def start_scan(
    services: ServicesDep, response: Response, request: DiscoveryScanRequest | None = None
) -> JobRead:
    running = services.jobs.running(DISCOVERY_JOB)
    if running is not None:
        response.headers["Location"] = f"/api/v1/jobs/{running.id}"
        return JobRead.from_job(running)

    options = replace(
        services.discovery_options, port_probe=(request or DiscoveryScanRequest()).port_probe
    )

    async def run(progress: ProgressReporter) -> DiscoveryResultRead:
        report = await services.discover.execute(options, progress)
        return DiscoveryResultRead.from_report(report, scanned_at=services.clock.now())

    job = services.jobs.start(DISCOVERY_JOB, run)
    await asyncio.sleep(0)  # Job anlaufen lassen, damit der Status "running" sichtbar ist
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return JobRead.from_job(job)


@router.get(
    "/candidates",
    response_model=DiscoveryResultRead,
    summary="Ergebnis des letzten erfolgreichen Scans",
)
def get_candidates(services: ServicesDep) -> DiscoveryResultRead:
    job = services.jobs.latest(DISCOVERY_JOB)
    if job is None or not isinstance(job.result, DiscoveryResultRead):
        return DiscoveryResultRead.empty()
    return job.result


@router.post(
    "/inspect",
    response_model=list[DiscoveredDeviceRead],
    summary="Gerät mit Zugangsdaten auslesen (ohne zu speichern)",
    description="Liest Modell, Firmware, MAC und Mesh-Rolle des Geräts sowie aller "
    "AVM-Knoten seines Mesh per TR-064. Das angesprochene Gerät steht an erster Stelle.",
)
def inspect_device(services: ServicesDep, body: DeviceAccessRequest) -> list[DiscoveredDeviceRead]:
    address = parse_lan_address(body.ip_address)
    credentials = Credentials(username=body.username, password=body.password.get_secret_value())
    devices = services.inspect.execute(address, credentials)
    return [DiscoveredDeviceRead.from_domain(device) for device in devices]
