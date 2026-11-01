"""SQLAlchemy-Implementierung des ``TopologyRepositoryPort``."""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session, selectinload

from fmo.application.ports.repositories import SnapshotSummary, StoredSnapshot
from fmo.domain.models import MacAddress, Topology, TopologyLink, TopologyNode, TopologyRadio
from fmo.domain.monitoring.retention import SnapshotRef
from fmo.infrastructure.persistence.orm import (
    Device,
    MeshLinkRow,
    SnapshotNode,
    SnapshotRadio,
    TopologySnapshot,
)


class SqlTopologyRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def save(
        self,
        network_id: int,
        topology: Topology,
        captured_at: datetime,
        *,
        mesh_available: bool,
    ) -> StoredSnapshot:
        device_ids = {
            mac: device_id
            for mac, device_id in self._session.execute(
                select(Device.mac, Device.id).where(Device.network_id == network_id)
            )
        }
        snapshot = TopologySnapshot(
            network_id=network_id,
            captured_at=captured_at,
            structure_hash=topology.structure_hash(),
            root_uid=topology.root_uid,
            mesh_available=mesh_available,
            node_count=len(topology.nodes),
            infrastructure_count=len(topology.infrastructure),
            link_count=len(topology.links),
        )
        rows: dict[str, SnapshotNode] = {}
        for node in topology.nodes:
            row = SnapshotNode(
                uid=node.uid,
                device_id=device_ids.get(node.mac.value) if node.mac else None,
                mac=node.mac.value if node.mac else None,
                name=node.name,
                model=node.model,
                firmware_version=node.firmware_version,
                ip_address=str(node.ip_address) if node.ip_address else None,
                node_kind=node.kind,
                device_type=node.device_type,
                mesh_role=node.mesh_role,
                is_meshed=node.is_meshed,
                parent_uid=node.parent_uid,
                hops=node.hops,
                uplink_uid=node.uplink_uid,
                supports_5ghz=node.supports_5ghz,
            )
            rows[node.uid] = row
            snapshot.nodes.append(row)
        for link in topology.links:
            snapshot.links.append(
                MeshLinkRow(
                    uid=link.uid,
                    source_node=rows[link.source_uid],
                    target_node=rows[link.target_uid],
                    medium=link.medium,
                    band=link.band,
                    rate_rx_mbps=link.cur_rate_rx_mbps,
                    rate_tx_mbps=link.cur_rate_tx_mbps,
                    max_rate_rx_mbps=link.max_rate_rx_mbps,
                    max_rate_tx_mbps=link.max_rate_tx_mbps,
                    signal_dbm=link.signal_dbm,
                    is_backhaul=link.is_backhaul,
                    is_uplink=link.is_uplink,
                    placement_hint=link.placement_hint,
                    availability_pct=link.availability_pct,
                )
            )
        for radio in topology.radios:
            snapshot.radios.append(
                SnapshotRadio(
                    node_uid=radio.node_uid,
                    interface_uid=radio.interface_uid,
                    band=radio.band,
                    is_access_point=radio.is_access_point,
                    channel=radio.channel,
                    channel_width_mhz=radio.channel_width_mhz,
                    channel_utilization=radio.channel_utilization,
                    noise_dbm=radio.noise_dbm,
                )
            )
        self._session.add(snapshot)
        self._session.flush()
        return StoredSnapshot(summary=_summary(snapshot), topology=topology)

    def latest(self, network_id: int) -> StoredSnapshot | None:
        row = self._session.scalars(
            self._full_query()
            .where(TopologySnapshot.network_id == network_id)
            .order_by(TopologySnapshot.captured_at.desc(), TopologySnapshot.id.desc())
            .limit(1)
        ).one_or_none()
        return _to_stored(row) if row else None

    def get(self, network_id: int, snapshot_id: int) -> StoredSnapshot | None:
        row = self._session.scalars(
            self._full_query().where(
                TopologySnapshot.network_id == network_id, TopologySnapshot.id == snapshot_id
            )
        ).one_or_none()
        return _to_stored(row) if row else None

    def list_summaries(self, network_id: int, *, limit: int, offset: int) -> list[SnapshotSummary]:
        rows = self._session.scalars(
            select(TopologySnapshot)
            .where(TopologySnapshot.network_id == network_id)
            .order_by(TopologySnapshot.captured_at.desc(), TopologySnapshot.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [_summary(row) for row in rows]

    def count(self, network_id: int) -> int:
        return int(
            self._session.scalar(
                select(func.count())
                .select_from(TopologySnapshot)
                .where(TopologySnapshot.network_id == network_id)
            )
            or 0
        )

    @staticmethod
    def _full_query() -> Select[tuple[TopologySnapshot]]:
        return select(TopologySnapshot).options(
            selectinload(TopologySnapshot.nodes),
            selectinload(TopologySnapshot.links).selectinload(MeshLinkRow.source_node),
            selectinload(TopologySnapshot.links).selectinload(MeshLinkRow.target_node),
            selectinload(TopologySnapshot.radios),
        )

    def snapshot_refs(self, network_id: int, before: datetime) -> list[SnapshotRef]:
        rows = self._session.execute(
            select(
                TopologySnapshot.id, TopologySnapshot.captured_at, TopologySnapshot.structure_hash
            )
            .where(TopologySnapshot.network_id == network_id, TopologySnapshot.captured_at < before)
            .order_by(TopologySnapshot.captured_at, TopologySnapshot.id)
        )
        return [
            SnapshotRef(id=row_id, captured_at=_utc(captured), structure_hash=structure)
            for row_id, captured, structure in rows
        ]

    def delete_snapshots(self, snapshot_ids: Sequence[int]) -> int:
        total = 0
        ids = list(snapshot_ids)
        for start in range(0, len(ids), 500):
            result = self._session.execute(
                delete(TopologySnapshot).where(TopologySnapshot.id.in_(ids[start : start + 500]))
            )
            total += result.rowcount or 0  # type: ignore[attr-defined]
        return total

    def summaries_between(
        self, network_id: int, start: datetime, end: datetime
    ) -> list[SnapshotSummary]:
        rows = self._session.scalars(
            select(TopologySnapshot)
            .where(
                TopologySnapshot.network_id == network_id,
                TopologySnapshot.captured_at >= start,
                TopologySnapshot.captured_at <= end,
            )
            .order_by(TopologySnapshot.captured_at, TopologySnapshot.id)
        )
        return [_summary(row) for row in rows]


def _summary(row: TopologySnapshot) -> SnapshotSummary:
    return SnapshotSummary(
        id=row.id,
        network_id=row.network_id,
        captured_at=row.captured_at,
        structure_hash=row.structure_hash,
        mesh_available=row.mesh_available,
        node_count=row.node_count,
        infrastructure_count=row.infrastructure_count,
        link_count=row.link_count,
    )


def _to_stored(row: TopologySnapshot) -> StoredSnapshot:
    nodes = tuple(
        TopologyNode(
            uid=node.uid,
            mac=MacAddress.parse(node.mac) if node.mac else None,
            name=node.name,
            model=node.model,
            firmware_version=node.firmware_version,
            ip_address=ipaddress.ip_address(node.ip_address) if node.ip_address else None,
            kind=node.node_kind,
            device_type=node.device_type,
            mesh_role=node.mesh_role,
            is_meshed=node.is_meshed,
            parent_uid=node.parent_uid,
            hops=node.hops,
            uplink_uid=node.uplink_uid,
            supports_5ghz=node.supports_5ghz,
        )
        for node in row.nodes
    )
    links = tuple(
        TopologyLink(
            uid=link.uid,
            source_uid=link.source_node.uid,
            target_uid=link.target_node.uid,
            medium=link.medium,
            band=link.band,
            cur_rate_rx_mbps=link.rate_rx_mbps,
            cur_rate_tx_mbps=link.rate_tx_mbps,
            max_rate_rx_mbps=link.max_rate_rx_mbps,
            max_rate_tx_mbps=link.max_rate_tx_mbps,
            signal_dbm=link.signal_dbm,
            is_backhaul=link.is_backhaul,
            is_uplink=link.is_uplink,
            placement_hint=link.placement_hint,
            availability_pct=link.availability_pct,
        )
        for link in row.links
    )
    radios = tuple(
        TopologyRadio(
            node_uid=radio.node_uid,
            interface_uid=radio.interface_uid,
            band=radio.band,
            is_access_point=radio.is_access_point,
            channel=radio.channel,
            channel_width_mhz=radio.channel_width_mhz,
            channel_utilization=radio.channel_utilization,
            noise_dbm=radio.noise_dbm,
        )
        for radio in row.radios
    )
    return StoredSnapshot(
        summary=_summary(row),
        topology=Topology(root_uid=row.root_uid, nodes=nodes, links=links, radios=radios),
    )


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
