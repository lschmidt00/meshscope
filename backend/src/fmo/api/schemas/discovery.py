"""Schemas für Geräteerkennung und Jobs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from fmo.application.jobs import Job, JobState
from fmo.application.use_cases.discover_devices import DiscoveryReport, PortProbeMode
from fmo.domain.models import DeviceType, DiscoveredDevice, DiscoverySource, MeshRole


class DiscoveredDeviceRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    ip_address: str | None
    mac: str | None
    model: str | None
    friendly_name: str | None
    manufacturer: str | None
    firmware_version: str | None
    hardware_version: str | None
    serial_number: str | None
    device_type: DeviceType
    mesh_role: MeshRole
    tr064_available: bool
    sources: list[DiscoverySource]

    @classmethod
    def from_domain(cls, device: DiscoveredDevice) -> DiscoveredDeviceRead:
        return cls(
            ip_address=str(device.ip_address) if device.ip_address else None,
            mac=device.mac.value if device.mac else None,
            model=device.model,
            friendly_name=device.friendly_name,
            manufacturer=device.manufacturer,
            firmware_version=device.firmware_version,
            hardware_version=device.hardware_version,
            serial_number=device.serial_number,
            device_type=device.device_type,
            mesh_role=device.mesh_role,
            tr064_available=device.tr064_available,
            sources=sorted(device.sources),
        )


class NetworkInterfaceRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    address: str
    network: str


class DiscoveryResultRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    scanned_at: datetime | None
    duration_s: float | None
    devices: list[DiscoveredDeviceRead]
    interfaces: list[NetworkInterfaceRead]
    warnings: list[str]

    @classmethod
    def from_report(cls, report: DiscoveryReport, scanned_at: datetime) -> DiscoveryResultRead:
        return cls(
            scanned_at=scanned_at,
            duration_s=report.duration_s,
            devices=[DiscoveredDeviceRead.from_domain(d) for d in report.devices],
            interfaces=[
                NetworkInterfaceRead(name=i.name, address=str(i.address), network=str(i.network))
                for i in report.interfaces
            ],
            warnings=list(report.warnings),
        )

    @classmethod
    def empty(cls) -> DiscoveryResultRead:
        return cls(scanned_at=None, duration_s=None, devices=[], interfaces=[], warnings=[])


class DiscoveryScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port_probe: PortProbeMode = Field(
        default=PortProbeMode.AUTO,
        description="TCP-Scan des Subnetzes: 'auto' nur wenn SSDP/DNS nichts finden.",
    )


class JobError(BaseModel):
    code: str
    message: str


class JobRead(BaseModel):
    id: str
    kind: Literal["discovery"]
    state: JobState
    progress: float
    message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: JobError | None
    result: DiscoveryResultRead | None

    @classmethod
    def from_job(cls, job: Job) -> JobRead:
        error = (
            JobError(code=job.error_code or "unknown", message=job.error_message or "")
            if job.state is JobState.FAILED
            else None
        )
        result = job.result if isinstance(job.result, DiscoveryResultRead) else None
        return cls(
            id=job.id,
            kind="discovery",
            state=job.state,
            progress=round(job.progress, 3),
            message=job.message,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            error=error,
            result=result,
        )


class DeviceAccessRequest(BaseModel):
    """Adresse und Zugangsdaten eines FRITZ!-Geräts (TR-064)."""

    model_config = ConfigDict(extra="forbid")

    ip_address: str = Field(examples=["192.168.178.1"], max_length=64)
    username: str | None = Field(
        default=None,
        max_length=64,
        description="FRITZ!Box-Benutzer; leer = zuletzt angemeldeter Benutzer (FRITZ!OS ≥ 7.24).",
    )
    password: SecretStr = Field(min_length=1, max_length=128)


class RegisterNetworkRequest(DeviceAccessRequest):
    name: str | None = Field(default=None, min_length=1, max_length=100)
