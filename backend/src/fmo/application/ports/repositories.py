"""Repository-Ports und die von ihnen gelieferten Lesemodelle."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from fmo.domain.models import (
    DeviceType,
    DiscoveredDevice,
    HealthScore,
    MacAddress,
    MeshRole,
    Recommendation,
    RecommendationStatus,
    Topology,
)


@dataclass(frozen=True, slots=True)
class StoredDevice:
    id: int
    network_id: int
    mac: str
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


@dataclass(frozen=True, slots=True)
class StoredNetwork:
    id: int
    name: str
    master_mac: str
    credential_ref: str | None
    tls_fingerprint: str | None
    created_at: datetime
    updated_at: datetime

    @property
    def has_credentials(self) -> bool:
        return self.credential_ref is not None


class NetworkRepositoryPort(Protocol):
    def get(self, network_id: int) -> StoredNetwork | None: ...

    def get_by_master_mac(self, master_mac: MacAddress) -> StoredNetwork | None: ...

    def list_all(self) -> list[StoredNetwork]: ...

    def create(self, *, name: str, master_mac: MacAddress) -> StoredNetwork: ...

    def set_credential_ref(self, network_id: int, credential_ref: str | None) -> None: ...

    def delete(self, network_id: int) -> None: ...

    def upsert_devices(
        self, network_id: int, devices: Sequence[DiscoveredDevice], seen_at: datetime
    ) -> list[StoredDevice]:
        """Legt Geräte an bzw. aktualisiert sie (Schlüssel: MAC). Geräte ohne MAC werden
        übersprungen, da sie nicht eindeutig zuordenbar sind."""
        ...

    def list_devices(self, network_id: int) -> list[StoredDevice]: ...


@dataclass(frozen=True, slots=True)
class SnapshotSummary:
    id: int
    network_id: int
    captured_at: datetime
    structure_hash: str
    mesh_available: bool
    node_count: int
    infrastructure_count: int
    link_count: int


@dataclass(frozen=True, slots=True)
class StoredSnapshot:
    summary: SnapshotSummary
    topology: Topology


class TopologyRepositoryPort(Protocol):
    def save(
        self,
        network_id: int,
        topology: Topology,
        captured_at: datetime,
        *,
        mesh_available: bool,
    ) -> StoredSnapshot: ...

    def latest(self, network_id: int) -> StoredSnapshot | None: ...

    def get(self, network_id: int, snapshot_id: int) -> StoredSnapshot | None: ...

    def list_summaries(self, network_id: int, *, limit: int, offset: int) -> list[SnapshotSummary]:
        """Neueste zuerst."""
        ...

    def count(self, network_id: int) -> int: ...

    def summaries_between(
        self, network_id: int, start: datetime, end: datetime
    ) -> list[SnapshotSummary]:
        """Älteste zuerst."""
        ...


@dataclass(frozen=True, slots=True)
class StoredHealthScore:
    id: int
    network_id: int
    snapshot_id: int | None
    computed_at: datetime
    score: HealthScore


class HealthRepositoryPort(Protocol):
    def save(
        self, network_id: int, snapshot_id: int | None, score: HealthScore, computed_at: datetime
    ) -> StoredHealthScore: ...

    def latest(self, network_id: int) -> StoredHealthScore | None: ...

    def get(self, network_id: int, score_id: int) -> StoredHealthScore | None: ...

    def list_recent(self, network_id: int, *, limit: int, offset: int) -> list[StoredHealthScore]:
        """Neueste zuerst."""
        ...

    def count(self, network_id: int) -> int: ...


@dataclass(frozen=True, slots=True)
class StoredRecommendation:
    id: int
    network_id: int
    status: RecommendationStatus
    recommendation: Recommendation
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None


class RecommendationRepositoryPort(Protocol):
    def sync(
        self,
        network_id: int,
        health_score_id: int | None,
        recommendations: Sequence[Recommendation],
        now: datetime,
    ) -> list[StoredRecommendation]:
        """Gleicht neue Empfehlungen mit den gespeicherten ab.

        * neu → ``open``
        * erneut aufgetreten: Inhalt aktualisieren; ``done``/``resolved`` → ``open``,
          ``dismissed`` bleibt ``dismissed``
        * offene, die nicht mehr auftreten → ``resolved``
        """
        ...

    def list(
        self, network_id: int, statuses: Sequence[RecommendationStatus] | None = None
    ) -> list[StoredRecommendation]: ...

    def get(self, network_id: int, recommendation_id: int) -> StoredRecommendation | None: ...

    def set_status(
        self, network_id: int, recommendation_id: int, status: RecommendationStatus, now: datetime
    ) -> StoredRecommendation | None: ...


class UnitOfWorkPort(Protocol):
    """Transaktionsklammer: alle Änderungen innerhalb von ``with`` werden gemeinsam
    übernommen oder verworfen."""

    @property
    def networks(self) -> NetworkRepositoryPort: ...

    @property
    def topology(self) -> TopologyRepositoryPort: ...

    @property
    def health(self) -> HealthRepositoryPort: ...

    @property
    def recommendations(self) -> RecommendationRepositoryPort: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...
