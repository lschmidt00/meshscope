"""SQLAlchemy-2.0-ORM-Modelle.

Die Modelle bilden das Persistenzschema ab (siehe docs/01-systemplanung.md, Kapitel 4).
Fachliche Regeln (z. B. MAC-Normalisierung) kommen aus der Domänenschicht; die ORM-Klassen
setzen sie an der Persistenzgrenze durch, damit keine ungültigen Daten gespeichert werden.

Phase 2: ``MeshNetwork``, ``Device``, ``Measurement``.
Phase 4: ``TopologySnapshot``, ``SnapshotNode``, ``MeshLinkRow`` (Tabelle ``mesh_link``,
inkl. AVM-Standortbewertung ``placement_hint``).
Phase 5: ``SnapshotRadio``, ``HealthScoreRow``, ``HealthScoreComponentRow``.
Phase 8: ``RecommendationRow``.
Phase 9: ``ReportRow``.
"""

from __future__ import annotations

import ipaddress
import math
import re
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

from fmo.domain.models import (
    DeviceType,
    Grade,
    HealthCategory,
    MacAddress,
    MeasurementResolution,
    MeasurementSubject,
    Medium,
    MeshRole,
    NodeKind,
    PlacementHint,
    Priority,
    RecommendationStatus,
    WifiBand,
)
from fmo.infrastructure.persistence.types import UTCDateTime, utcnow

# Einheitliche Constraint-Namen sind Voraussetzung für reproduzierbare Alembic-Migrationen
# (insbesondere für SQLite-Batch-Migrationen, die Tabellen neu aufbauen).
NAMING_CONVENTION: Final = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

_METRIC_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")

# INTEGER PRIMARY KEY ist in SQLite ein Alias für die ROWID (effizient, autoinkrementierend);
# andere Datenbanken erhalten BIGINT.
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")


def _str_enum[E: StrEnum](enum_cls: type[E], name: str) -> Enum:
    """Speichert StrEnums über ihren Wert (nicht den Namen) mit CHECK-Constraint."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        length=max(len(member.value) for member in enum_cls),
        values_callable=lambda members: [member.value for member in members],
    )


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False
    )


def _normalize_mac(value: str) -> str:
    return MacAddress.parse(value).value


class MeshNetwork(TimestampMixin, Base):
    """Ein physisches Heimnetz, eindeutig identifiziert über die MAC des Mesh Masters."""

    __tablename__ = "mesh_network"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="Heimnetz")
    master_mac: Mapped[str] = mapped_column(String(17), nullable=False, unique=True)
    credential_ref: Mapped[str | None] = mapped_column(
        String(255),
        doc="Schlüsselname im Windows Credential Manager – niemals das Passwort selbst.",
    )
    tls_fingerprint: Mapped[str | None] = mapped_column(
        String(95), doc="SHA-256-Fingerprint des Gerätezertifikats (Trust on First Use)."
    )

    devices: Mapped[list[Device]] = relationship(
        back_populates="network",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Device.id",
    )
    measurements: Mapped[list[Measurement]] = relationship(
        back_populates="network",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="noload",
    )

    @property
    def has_credentials(self) -> bool:
        return self.credential_ref is not None

    @validates("master_mac")
    def _validate_master_mac(self, _key: str, value: str) -> str:
        return _normalize_mac(value)

    @validates("name")
    def _validate_name(self, _key: str, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            msg = "Der Netzwerkname darf nicht leer sein."
            raise ValueError(msg)
        return stripped

    def __repr__(self) -> str:
        return f"MeshNetwork(id={self.id!r}, name={self.name!r}, master_mac={self.master_mac!r})"


class Device(TimestampMixin, Base):
    """AVM-Infrastrukturgerät (FRITZ!Box, FRITZ!Repeater, FRITZ!Powerline)."""

    __tablename__ = "device"
    __table_args__ = (UniqueConstraint("network_id", "mac"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("mesh_network.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mac: Mapped[str] = mapped_column(String(17), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    hostname: Mapped[str | None] = mapped_column(String(255))
    vendor: Mapped[str] = mapped_column(String(64), nullable=False, default="AVM")
    model: Mapped[str | None] = mapped_column(String(100))
    hardware_version: Mapped[str | None] = mapped_column(String(64))
    firmware_version: Mapped[str | None] = mapped_column(String(32))
    serial_number: Mapped[str | None] = mapped_column(String(64))
    device_type: Mapped[DeviceType] = mapped_column(
        _str_enum(DeviceType, "device_type"), nullable=False, default=DeviceType.UNKNOWN
    )
    mesh_role: Mapped[MeshRole] = mapped_column(
        _str_enum(MeshRole, "mesh_role"), nullable=False, default=MeshRole.UNKNOWN
    )
    tr064_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    network: Mapped[MeshNetwork] = relationship(back_populates="devices")

    @validates("mac")
    def _validate_mac(self, _key: str, value: str) -> str:
        return _normalize_mac(value)

    @validates("ip_address")
    def _validate_ip(self, _key: str, value: str | None) -> str | None:
        if value is None:
            return None
        return str(ipaddress.ip_address(value.strip()))

    def __repr__(self) -> str:
        return (
            f"Device(id={self.id!r}, mac={self.mac!r}, model={self.model!r}, "
            f"mesh_role={self.mesh_role.value if self.mesh_role else None!r})"
        )


class Measurement(Base):
    """Einzelner Messwert einer Zeitreihe im Langformat (siehe ADR-004)."""

    __tablename__ = "measurement"
    __table_args__ = (
        Index("ix_measurement_series", "network_id", "subject_key", "metric", "ts"),
        Index("ix_measurement_ts_resolution", "ts", "resolution"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("mesh_network.id", ondelete="CASCADE"), nullable=False
    )
    subject_type: Mapped[MeasurementSubject] = mapped_column(
        _str_enum(MeasurementSubject, "measurement_subject"), nullable=False
    )
    subject_key: Mapped[str] = mapped_column(String(64), nullable=False)
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    ts: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    resolution: Mapped[MeasurementResolution] = mapped_column(
        _str_enum(MeasurementResolution, "measurement_resolution"),
        nullable=False,
        default=MeasurementResolution.RAW,
    )

    network: Mapped[MeshNetwork] = relationship(back_populates="measurements")

    @validates("metric")
    def _validate_metric(self, _key: str, value: str) -> str:
        if not _METRIC_PATTERN.match(value):
            msg = (
                "Metrikname muss dem Schema '<bereich>.<kennzahl>' in Kleinbuchstaben folgen, "
                f"z. B. 'link.rate_tx_mbps'; erhalten: {value!r}"
            )
            raise ValueError(msg)
        return value

    @validates("value")
    def _validate_value(self, _key: str, value: float) -> float:
        as_float = float(value)
        if not math.isfinite(as_float):
            msg = f"Messwert muss endlich sein, erhalten: {value!r}"
            raise ValueError(msg)
        return as_float

    @validates("subject_key")
    def _validate_subject_key(self, _key: str, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            msg = "subject_key darf nicht leer sein."
            raise ValueError(msg)
        return stripped

    def __repr__(self) -> str:
        return (
            f"Measurement(metric={self.metric!r}, subject={self.subject_key!r}, "
            f"value={self.value!r}, ts={self.ts!r})"
        )


class TopologySnapshot(Base):
    """Zustand der Mesh-Topologie zu einem Zeitpunkt."""

    __tablename__ = "topology_snapshot"
    __table_args__ = (Index("ix_topology_snapshot_network_captured", "network_id", "captured_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("mesh_network.id", ondelete="CASCADE"), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    structure_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    root_uid: Mapped[str | None] = mapped_column(String(64))
    mesh_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    node_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    infrastructure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    link_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    nodes: Mapped[list[SnapshotNode]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SnapshotNode.id",
    )
    links: Mapped[list[MeshLinkRow]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="MeshLinkRow.id",
    )
    radios: Mapped[list[SnapshotRadio]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SnapshotRadio.id",
    )


class SnapshotNode(Base):
    """Knoten eines Snapshots (AVM-Infrastruktur und Clients)."""

    __tablename__ = "snapshot_node"
    __table_args__ = (UniqueConstraint("snapshot_id", "uid"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("topology_snapshot.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[int | None] = mapped_column(ForeignKey("device.id", ondelete="SET NULL"))
    uid: Mapped[str] = mapped_column(String(64), nullable=False)
    mac: Mapped[str | None] = mapped_column(String(17))
    name: Mapped[str | None] = mapped_column(String(255))
    model: Mapped[str | None] = mapped_column(String(100))
    firmware_version: Mapped[str | None] = mapped_column(String(32))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    node_kind: Mapped[NodeKind] = mapped_column(_str_enum(NodeKind, "node_kind"), nullable=False)
    device_type: Mapped[DeviceType] = mapped_column(
        _str_enum(DeviceType, "snapshot_device_type"), nullable=False
    )
    mesh_role: Mapped[MeshRole] = mapped_column(
        _str_enum(MeshRole, "snapshot_mesh_role"), nullable=False
    )
    is_meshed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parent_uid: Mapped[str | None] = mapped_column(String(64))
    hops: Mapped[int | None] = mapped_column(Integer)
    uplink_uid: Mapped[str | None] = mapped_column(String(64))
    supports_5ghz: Mapped[bool | None] = mapped_column(Boolean)

    snapshot: Mapped[TopologySnapshot] = relationship(back_populates="nodes")


class MeshLinkRow(Base):
    """Gerichtete Verbindung eines Snapshots (Tabelle ``mesh_link``)."""

    __tablename__ = "mesh_link"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("topology_snapshot.id", ondelete="CASCADE"), nullable=False, index=True
    )
    uid: Mapped[str] = mapped_column(String(64), nullable=False)
    source_node_id: Mapped[int] = mapped_column(
        ForeignKey("snapshot_node.id", ondelete="CASCADE"), nullable=False
    )
    target_node_id: Mapped[int] = mapped_column(
        ForeignKey("snapshot_node.id", ondelete="CASCADE"), nullable=False
    )
    medium: Mapped[Medium] = mapped_column(_str_enum(Medium, "link_medium"), nullable=False)
    band: Mapped[WifiBand | None] = mapped_column(_str_enum(WifiBand, "wifi_band"))
    rate_rx_mbps: Mapped[float | None] = mapped_column(Float)
    rate_tx_mbps: Mapped[float | None] = mapped_column(Float)
    max_rate_rx_mbps: Mapped[float | None] = mapped_column(Float)
    max_rate_tx_mbps: Mapped[float | None] = mapped_column(Float)
    signal_dbm: Mapped[int | None] = mapped_column(Integer)
    is_backhaul: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_uplink: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    placement_hint: Mapped[PlacementHint | None] = mapped_column(
        _str_enum(PlacementHint, "placement_hint")
    )
    availability_pct: Mapped[int | None] = mapped_column(Integer)

    snapshot: Mapped[TopologySnapshot] = relationship(back_populates="links")
    source_node: Mapped[SnapshotNode] = relationship(foreign_keys=[source_node_id])
    target_node: Mapped[SnapshotNode] = relationship(foreign_keys=[target_node_id])


class SnapshotRadio(Base):
    """Funkmodul eines AVM-Geräts im Snapshot (Kanal, Breite, Auslastung, Rauschen)."""

    __tablename__ = "snapshot_radio"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("topology_snapshot.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    interface_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    band: Mapped[WifiBand] = mapped_column(_str_enum(WifiBand, "radio_band"), nullable=False)
    is_access_point: Mapped[bool] = mapped_column(Boolean, nullable=False)
    channel: Mapped[int | None] = mapped_column(Integer)
    channel_width_mhz: Mapped[int | None] = mapped_column(Integer)
    channel_utilization: Mapped[int | None] = mapped_column(Integer)
    noise_dbm: Mapped[int | None] = mapped_column(Integer)

    snapshot: Mapped[TopologySnapshot] = relationship(back_populates="radios")


class HealthScoreRow(Base):
    """Berechneter Health-Score (Tabelle ``health_score``)."""

    __tablename__ = "health_score"
    __table_args__ = (Index("ix_health_score_network_computed", "network_id", "computed_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("mesh_network.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("topology_snapshot.id", ondelete="SET NULL")
    )
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    total: Mapped[float] = mapped_column(Float, nullable=False)
    grade: Mapped[Grade] = mapped_column(_str_enum(Grade, "health_grade"), nullable=False)
    coverage: Mapped[float] = mapped_column(Float, nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(16), nullable=False)
    weights_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    components: Mapped[list[HealthScoreComponentRow]] = relationship(
        back_populates="health_score",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="HealthScoreComponentRow.id",
    )


class HealthScoreComponentRow(Base):
    """Teilbewertung eines Health-Scores (Tabelle ``health_score_component``)."""

    __tablename__ = "health_score_component"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    health_score_id: Mapped[int] = mapped_column(
        ForeignKey("health_score.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[HealthCategory] = mapped_column(
        _str_enum(HealthCategory, "health_category"), nullable=False
    )
    score: Mapped[float | None] = mapped_column(Float)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    coverage: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    findings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    health_score: Mapped[HealthScoreRow] = relationship(back_populates="components")


class RecommendationRow(Base):
    """Optimierungsempfehlung mit Statusverlauf (Tabelle ``recommendation``)."""

    __tablename__ = "recommendation"
    __table_args__ = (UniqueConstraint("network_id", "fingerprint"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("mesh_network.id", ondelete="CASCADE"), nullable=False, index=True
    )
    health_score_id: Mapped[int | None] = mapped_column(
        ForeignKey("health_score.id", ondelete="SET NULL")
    )
    fingerprint: Mapped[str] = mapped_column(String(160), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[Priority] = mapped_column(
        _str_enum(Priority, "recommendation_priority"), nullable=False
    )
    category: Mapped[HealthCategory] = mapped_column(
        _str_enum(HealthCategory, "recommendation_category"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    actions_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    subject_key: Mapped[str | None] = mapped_column(String(64))
    subject_label: Mapped[str | None] = mapped_column(String(255))
    expected_gain_points: Mapped[float | None] = mapped_column(Float)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[RecommendationStatus] = mapped_column(
        _str_enum(RecommendationStatus, "recommendation_status"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ReportRow(Base):
    """Erzeugter PDF-Bericht (Tabelle ``report``). Die Datei liegt im Berichtsverzeichnis."""

    __tablename__ = "report"
    __table_args__ = (Index("ix_report_network_created", "network_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("mesh_network.id", ondelete="CASCADE"), nullable=False
    )
    health_score_id: Mapped[int | None] = mapped_column(
        ForeignKey("health_score.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    period_start: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    period_end: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    """Dateiname relativ zum Berichtsverzeichnis (portabel bei verschobenem Datenordner)."""
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    anonymized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
