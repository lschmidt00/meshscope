"""Use Cases der Mesh-Topologie."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fmo.application.ports.clock import ClockPort
from fmo.application.ports.credentials import CredentialStorePort
from fmo.application.ports.repositories import SnapshotSummary, StoredSnapshot
from fmo.application.ports.topology import MeshTopologyPort, TopologyReading
from fmo.application.use_cases.networks import (
    UnitOfWorkFactory,
    load_network_access,
    require_network,
)
from fmo.core.errors import NotFoundError
from fmo.domain.models import DiscoveredDevice, DiscoverySource, MacAddress, Topology
from fmo.domain.topology.builder import build_topology

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 200


def topology_from_reading(reading: TopologyReading, *, root_mac: MacAddress | None) -> Topology:
    return build_topology(reading.observation, root_mac=root_mac or reading.device.mac)


def infrastructure_devices(topology: Topology, own: DiscoveredDevice) -> list[DiscoveredDevice]:
    """AVM-Infrastruktur der Topologie als Geräte für das Inventar (eigenes Gerät zuerst)."""
    devices = [own]
    for node in topology.infrastructure:
        if node.mac is None or node.mac == own.mac:
            continue
        devices.append(
            DiscoveredDevice(
                ip_address=node.ip_address,
                mac=node.mac,
                model=node.model,
                friendly_name=node.name,
                manufacturer="AVM",
                firmware_version=node.firmware_version,
                device_type=node.device_type,
                mesh_role=node.mesh_role,
                sources=frozenset({DiscoverySource.MESH_LIST}),
            )
        )
    return devices


class RefreshTopology:
    """Liest die Topologie eines registrierten Netzwerks, aktualisiert das Geräteinventar und
    speichert einen Snapshot."""

    def __init__(
        self,
        *,
        reader: MeshTopologyPort,
        uow_factory: UnitOfWorkFactory,
        credentials: CredentialStorePort,
        clock: ClockPort,
    ) -> None:
        self._reader = reader
        self._uow_factory = uow_factory
        self._credentials = credentials
        self._clock = clock

    def execute(self, network_id: int) -> StoredSnapshot:
        access = load_network_access(self._uow_factory, self._credentials, network_id)
        reading = self._reader.read_topology(access.address, access.credentials)
        topology = topology_from_reading(
            reading, root_mac=MacAddress.parse(access.network.master_mac)
        )
        now = self._clock.now()
        with self._uow_factory() as uow:
            uow.networks.upsert_devices(
                network_id, infrastructure_devices(topology, reading.device), now
            )
            stored = uow.topology.save(
                network_id, topology, now, mesh_available=reading.mesh_available
            )
        logger.info(
            "Topologie gespeichert",
            extra={
                "network_id": network_id,
                "snapshot_id": stored.summary.id,
                "nodes": stored.summary.node_count,
                "links": stored.summary.link_count,
            },
        )
        return stored


@dataclass(frozen=True, slots=True)
class SnapshotPage:
    items: list[SnapshotSummary]
    total: int
    limit: int
    offset: int


class TopologyQueries:
    def __init__(self, *, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    def latest(self, network_id: int) -> StoredSnapshot:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            snapshot = uow.topology.latest(network_id)
        if snapshot is None:
            raise NotFoundError(
                "Für dieses Netzwerk wurde noch keine Topologie erfasst.",
                details={"network_id": network_id},
            )
        return snapshot

    def get(self, network_id: int, snapshot_id: int) -> StoredSnapshot:
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            snapshot = uow.topology.get(network_id, snapshot_id)
        if snapshot is None:
            raise NotFoundError(
                f"Snapshot {snapshot_id} wurde nicht gefunden.",
                details={"network_id": network_id, "snapshot_id": snapshot_id},
            )
        return snapshot

    def list_snapshots(self, network_id: int, *, limit: int = 50, offset: int = 0) -> SnapshotPage:
        limit = max(1, min(limit, MAX_PAGE_SIZE))
        offset = max(0, offset)
        with self._uow_factory() as uow:
            require_network(uow, network_id)
            items = uow.topology.list_summaries(network_id, limit=limit, offset=offset)
            total = uow.topology.count(network_id)
        return SnapshotPage(items=items, total=total, limit=limit, offset=offset)
