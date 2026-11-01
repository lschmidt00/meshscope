"""Use Cases rund um Mesh-Netzwerke und ihre AVM-Geräte (authentifizierter Zugriff)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.credentials import CredentialStorePort
from fmo.application.ports.discovery import IPAddress, MacLookupPort, Tr064InspectorPort
from fmo.application.ports.reporting import ReportFileStorePort
from fmo.application.ports.repositories import StoredDevice, StoredNetwork, UnitOfWorkPort
from fmo.core.errors import ConfigurationError, NotFoundError, ValidationError
from fmo.domain.models import (
    Credentials,
    DiscoveredDevice,
    DiscoverySource,
    MacAddress,
    MeshRole,
    parse_lan_address,
)

logger = logging.getLogger(__name__)

UnitOfWorkFactory = Callable[[], UnitOfWorkPort]


def credential_ref_for(master_mac: MacAddress) -> str:
    """Schlüsselname der Zugangsdaten im Credential Store (enthält kein Geheimnis)."""
    return f"network:{master_mac.value}"


def select_master(devices: list[DiscoveredDevice]) -> DiscoveredDevice:
    """Bestimmt den Mesh Master; ohne Mesh ist das angesprochene Gerät (Index 0) der Master."""
    if not devices:
        msg = "Es wurden keine Geräte gelesen."
        raise ValidationError(msg)
    for device in devices:
        if device.mesh_role is MeshRole.MASTER:
            return device
    return devices[0]


class InspectDevice:
    """Liest ein Gerät (und sein Mesh) mit Zugangsdaten aus, ohne etwas zu speichern."""

    def __init__(self, inspector: Tr064InspectorPort, mac_lookup: MacLookupPort) -> None:
        self._inspector = inspector
        self._mac_lookup = mac_lookup

    def execute(self, address: IPAddress, credentials: Credentials) -> list[DiscoveredDevice]:
        devices = self._inspector.inspect(address, credentials)
        return [self._complete_mac(device) for device in devices]

    def _complete_mac(self, device: DiscoveredDevice) -> DiscoveredDevice:
        if device.mac is not None or device.ip_address is None:
            return device
        mac = self._mac_lookup.lookup(device.ip_address)
        if mac is None:
            return device
        return replace(device, mac=mac, sources=device.sources | {DiscoverySource.ARP_CACHE})


@dataclass(frozen=True, slots=True)
class NetworkWithDevices:
    network: StoredNetwork
    devices: list[StoredDevice]
    created: bool


class RegisterNetwork:
    """Legt ein Mesh-Netzwerk an (oder aktualisiert es) und hinterlegt die Zugangsdaten.

    Idempotent: Ein erneuter Aufruf für dasselbe Mesh (gleiche Master-MAC) aktualisiert
    Zugangsdaten und Geräte, statt einen Konflikt zu melden.
    """

    def __init__(
        self,
        *,
        inspect: InspectDevice,
        uow_factory: UnitOfWorkFactory,
        credentials: CredentialStorePort,
        clock: ClockPort,
    ) -> None:
        self._inspect = inspect
        self._uow_factory = uow_factory
        self._credentials = credentials
        self._clock = clock

    def execute(
        self, address: IPAddress, credentials: Credentials, name: str | None = None
    ) -> NetworkWithDevices:
        devices = self._inspect.execute(address, credentials)
        master = select_master(devices)
        if master.mac is None:
            msg = "Die MAC-Adresse des Mesh Masters konnte nicht ermittelt werden."
            raise ValidationError(msg)
        ref = credential_ref_for(master.mac)

        with self._uow_factory() as uow:
            existing = uow.networks.get_by_master_mac(master.mac)
            network = existing or uow.networks.create(
                name=name or "Heimnetz", master_mac=master.mac
            )
            self._credentials.save(ref, credentials)
            uow.networks.set_credential_ref(network.id, ref)
            stored_devices = uow.networks.upsert_devices(network.id, devices, self._clock.now())
            network = uow.networks.get(network.id) or network

        logger.info(
            "Netzwerk registriert",
            extra={
                "network_id": network.id,
                "device_count": len(stored_devices),
                "network_created": existing is None,
            },
        )
        return NetworkWithDevices(network=network, devices=stored_devices, created=existing is None)


class RefreshNetworkDevices:
    """Liest die Geräte eines registrierten Netzwerks mit den gespeicherten Zugangsdaten neu."""

    def __init__(
        self,
        *,
        inspect: InspectDevice,
        uow_factory: UnitOfWorkFactory,
        credentials: CredentialStorePort,
        clock: ClockPort,
    ) -> None:
        self._inspect = inspect
        self._uow_factory = uow_factory
        self._credentials = credentials
        self._clock = clock

    def execute(self, network_id: int) -> NetworkWithDevices:
        access = load_network_access(self._uow_factory, self._credentials, network_id)
        devices = self._inspect.execute(access.address, access.credentials)
        with self._uow_factory() as uow:
            stored = uow.networks.upsert_devices(network_id, devices, self._clock.now())
        return NetworkWithDevices(network=access.network, devices=stored, created=False)


@dataclass(frozen=True, slots=True)
class NetworkAccess:
    network: StoredNetwork
    address: IPAddress
    credentials: Credentials


def load_network_access(
    uow_factory: UnitOfWorkFactory, store: CredentialStorePort, network_id: int
) -> NetworkAccess:
    """Lädt Netzwerk, gespeicherte Zugangsdaten und die IP-Adresse des Mesh Masters."""
    with uow_factory() as uow:
        network = require_network(uow, network_id)
        known = uow.networks.list_devices(network_id)
    if network.credential_ref is None:
        msg = "Für dieses Netzwerk sind keine Zugangsdaten hinterlegt."
        raise ConfigurationError(msg)
    credentials = store.load(network.credential_ref)
    if credentials is None:
        msg = "Die gespeicherten Zugangsdaten wurden im Credential Store nicht gefunden."
        raise ConfigurationError(msg)
    return NetworkAccess(
        network=network, address=master_address(network, known), credentials=credentials
    )


class NetworkQueries:
    """Lesende Abfragen und Löschen."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        credentials: CredentialStorePort,
        report_files: ReportFileStorePort | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._credentials = credentials
        self._report_files = report_files

    def list_networks(self) -> list[StoredNetwork]:
        with self._uow_factory() as uow:
            return uow.networks.list_all()

    def get_network(self, network_id: int) -> StoredNetwork:
        with self._uow_factory() as uow:
            return require_network(uow, network_id)

    def list_devices(self, network_id: int) -> list[StoredDevice]:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            return uow.networks.list_devices(network_id)

    def delete_network(self, network_id: int) -> None:
        with self._uow_factory() as uow:
            network = require_network(uow, network_id)
            report_files = [r.file_name for r in uow.reports.list(network_id)]
            uow.networks.delete(network_id)
        if network.credential_ref is not None:
            self._credentials.delete(network.credential_ref)
        if self._report_files is not None:
            for name in report_files:
                self._report_files.delete(name)


def require_network(uow: UnitOfWorkPort, network_id: int) -> StoredNetwork:
    network = uow.networks.get(network_id)
    if network is None:
        raise NotFoundError(
            f"Netzwerk {network_id} wurde nicht gefunden.", details={"network_id": network_id}
        )
    return network


def master_address(network: StoredNetwork, devices: list[StoredDevice]) -> IPAddress:
    by_mac = {device.mac: device for device in devices}
    preferred = by_mac.get(network.master_mac)
    ordered = [preferred, *devices] if preferred else devices
    for device in ordered:
        if device is not None and device.ip_address:
            return parse_lan_address(device.ip_address)
    msg = "Für den Mesh Master ist keine IP-Adresse bekannt; bitte Netzwerk neu einrichten."
    raise ConfigurationError(msg)
