"""Ausgabe-Schemas der Kernmodelle (Netzwerk, Gerät, Messung).

Die Schemas definieren den öffentlichen API-Vertrag und sind von den ORM-Modellen
entkoppelt: interne Felder wie ``credential_ref`` werden nicht nach außen gegeben.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from fmo.domain.models import (
    DeviceType,
    MeasurementResolution,
    MeasurementSubject,
    MeshRole,
)

MAC_PATTERN = r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$"


class _ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


class MeshNetworkRead(_ReadModel):
    id: int
    name: str
    master_mac: str = Field(pattern=MAC_PATTERN)
    has_credentials: bool = Field(description="True, wenn Zugangsdaten hinterlegt sind.")
    tls_fingerprint: str | None
    created_at: datetime
    updated_at: datetime


class DeviceRead(_ReadModel):
    id: int
    network_id: int
    mac: str = Field(pattern=MAC_PATTERN)
    ip_address: str | None
    hostname: str | None
    vendor: str
    model: str | None
    hardware_version: str | None
    firmware_version: str | None
    serial_number: str | None
    device_type: DeviceType
    mesh_role: MeshRole
    tr064_available: bool
    first_seen: datetime
    last_seen: datetime


class NetworkDetailRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    network: MeshNetworkRead
    devices: list[DeviceRead]


class MeasurementRead(_ReadModel):
    id: int
    network_id: int
    subject_type: MeasurementSubject
    subject_key: str
    metric: str
    value: float
    unit: str
    ts: datetime
    resolution: MeasurementResolution
