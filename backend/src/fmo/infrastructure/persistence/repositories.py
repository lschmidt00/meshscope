"""SQLAlchemy-Implementierung der Repository-Ports."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from types import TracebackType
from typing import Self

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from fmo.application.ports.repositories import StoredDevice, StoredNetwork
from fmo.core.errors import NotFoundError
from fmo.domain.models import DeviceType, DiscoveredDevice, MacAddress, MeshRole
from fmo.infrastructure.persistence.database import Database
from fmo.infrastructure.persistence.health_repository import SqlHealthRepository
from fmo.infrastructure.persistence.measurement_repository import SqlMeasurementRepository
from fmo.infrastructure.persistence.orm import Device, MeshNetwork
from fmo.infrastructure.persistence.recommendation_repository import (
    SqlRecommendationRepository,
)
from fmo.infrastructure.persistence.report_repository import SqlReportRepository
from fmo.infrastructure.persistence.topology_repository import SqlTopologyRepository


def _to_network(row: MeshNetwork) -> StoredNetwork:
    return StoredNetwork(
        id=row.id,
        name=row.name,
        master_mac=row.master_mac,
        credential_ref=row.credential_ref,
        tls_fingerprint=row.tls_fingerprint,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_device(row: Device) -> StoredDevice:
    return StoredDevice(
        id=row.id,
        network_id=row.network_id,
        mac=row.mac,
        ip_address=row.ip_address,
        hostname=row.hostname,
        vendor=row.vendor,
        model=row.model,
        hardware_version=row.hardware_version,
        firmware_version=row.firmware_version,
        serial_number=row.serial_number,
        device_type=row.device_type,
        mesh_role=row.mesh_role,
        tr064_available=row.tr064_available,
        first_seen=row.first_seen,
        last_seen=row.last_seen,
    )


class SqlNetworkRepository:
    """Implementiert ``NetworkRepositoryPort``."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, network_id: int) -> StoredNetwork | None:
        row = self._session.get(MeshNetwork, network_id)
        return _to_network(row) if row else None

    def get_by_master_mac(self, master_mac: MacAddress) -> StoredNetwork | None:
        row = self._session.scalars(
            select(MeshNetwork).where(MeshNetwork.master_mac == master_mac.value)
        ).one_or_none()
        return _to_network(row) if row else None

    def list_all(self) -> list[StoredNetwork]:
        rows = self._session.scalars(select(MeshNetwork).order_by(MeshNetwork.id))
        return [_to_network(row) for row in rows]

    def create(self, *, name: str, master_mac: MacAddress) -> StoredNetwork:
        row = MeshNetwork(name=name, master_mac=master_mac.value)
        self._session.add(row)
        self._session.flush()
        return _to_network(row)

    def set_credential_ref(self, network_id: int, credential_ref: str | None) -> None:
        row = self._require(network_id)
        row.credential_ref = credential_ref
        self._session.flush()

    def delete(self, network_id: int) -> None:
        self._session.execute(delete(MeshNetwork).where(MeshNetwork.id == network_id))

    def upsert_devices(
        self, network_id: int, devices: Sequence[DiscoveredDevice], seen_at: datetime
    ) -> list[StoredDevice]:
        self._require(network_id)
        existing = {
            row.mac: row
            for row in self._session.scalars(select(Device).where(Device.network_id == network_id))
        }
        for device in devices:
            if device.mac is None:
                continue
            row = existing.get(device.mac.value)
            if row is None:
                row = Device(network_id=network_id, mac=device.mac.value, first_seen=seen_at)
                self._session.add(row)
                existing[row.mac] = row
            _apply(row, device, seen_at)
        self._session.flush()
        return self.list_devices(network_id)

    def list_devices(self, network_id: int) -> list[StoredDevice]:
        rows = self._session.scalars(
            select(Device).where(Device.network_id == network_id).order_by(Device.id)
        )
        return [_to_device(row) for row in rows]

    def _require(self, network_id: int) -> MeshNetwork:
        row = self._session.get(MeshNetwork, network_id)
        if row is None:
            raise NotFoundError(details={"network_id": network_id})
        return row


def _apply(row: Device, device: DiscoveredDevice, seen_at: datetime) -> None:
    """Übernimmt bekannte Werte; unbekannte Werte überschreiben gespeicherte nicht."""
    if device.ip_address is not None:
        row.ip_address = str(device.ip_address)
    row.hostname = device.friendly_name or row.hostname
    row.vendor = device.manufacturer or row.vendor or "AVM"
    row.model = device.model or row.model
    row.hardware_version = device.hardware_version or row.hardware_version
    row.firmware_version = device.firmware_version or row.firmware_version
    row.serial_number = device.serial_number or row.serial_number
    if device.device_type is not DeviceType.UNKNOWN or row.device_type is None:
        row.device_type = device.device_type
    if device.mesh_role is not MeshRole.UNKNOWN or row.mesh_role is None:
        row.mesh_role = device.mesh_role
    row.tr064_available = device.tr064_available or bool(row.tr064_available)
    row.last_seen = seen_at


class SqlUnitOfWork:
    """Implementiert ``UnitOfWorkPort``: eine Session = eine Transaktion."""

    def __init__(self, database: Database) -> None:
        self._context = database.session()
        self._networks: SqlNetworkRepository | None = None
        self._topology: SqlTopologyRepository | None = None
        self._health: SqlHealthRepository | None = None
        self._recommendations: SqlRecommendationRepository | None = None
        self._measurements: SqlMeasurementRepository | None = None
        self._reports: SqlReportRepository | None = None

    @property
    def networks(self) -> SqlNetworkRepository:
        if self._networks is None:
            msg = "Unit of Work ist nicht geöffnet (Verwendung nur innerhalb von 'with')."
            raise RuntimeError(msg)
        return self._networks

    @property
    def topology(self) -> SqlTopologyRepository:
        if self._topology is None:
            msg = "Unit of Work ist nicht geöffnet (Verwendung nur innerhalb von 'with')."
            raise RuntimeError(msg)
        return self._topology

    @property
    def health(self) -> SqlHealthRepository:
        if self._health is None:
            msg = "Unit of Work ist nicht geöffnet (Verwendung nur innerhalb von 'with')."
            raise RuntimeError(msg)
        return self._health

    @property
    def recommendations(self) -> SqlRecommendationRepository:
        if self._recommendations is None:
            msg = "Unit of Work ist nicht geöffnet (Verwendung nur innerhalb von 'with')."
            raise RuntimeError(msg)
        return self._recommendations

    @property
    def measurements(self) -> SqlMeasurementRepository:
        if self._measurements is None:
            msg = "Unit of Work ist nicht geöffnet (Verwendung nur innerhalb von 'with')."
            raise RuntimeError(msg)
        return self._measurements

    @property
    def reports(self) -> SqlReportRepository:
        if self._reports is None:
            msg = "Unit of Work ist nicht geöffnet (Verwendung nur innerhalb von 'with')."
            raise RuntimeError(msg)
        return self._reports

    def __enter__(self) -> Self:
        session = self._context.__enter__()
        self._networks = SqlNetworkRepository(session)
        self._topology = SqlTopologyRepository(session)
        self._health = SqlHealthRepository(session)
        self._recommendations = SqlRecommendationRepository(session)
        self._measurements = SqlMeasurementRepository(session)
        self._reports = SqlReportRepository(session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._networks = None
        self._topology = None
        self._health = None
        self._recommendations = None
        self._measurements = None
        self._reports = None
        self._context.__exit__(exc_type, exc, traceback)
