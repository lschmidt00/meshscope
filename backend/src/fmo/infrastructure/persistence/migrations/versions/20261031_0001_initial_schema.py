"""Initiales Schema: mesh_network, device, measurement

Revision ID: 0001_initial
Revises:
Create Date: 2026-10-31 22:13:08+00:00

Hinweis: Migrationen importieren bewusst keine Anwendungstypen. Zeitstempelspalten sind
in der Datenbank schlichte DATETIME-Spalten; die UTC-Normalisierung übernimmt der
ORM-Typ ``UTCDateTime`` zur Laufzeit.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID_TYPE = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(
        *values,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=max(len(v) for v in values),
    )


def upgrade() -> None:
    op.create_table(
        "mesh_network",
        sa.Column("id", ID_TYPE, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("master_mac", sa.String(length=17), nullable=False),
        sa.Column("credential_ref", sa.String(length=255), nullable=True),
        sa.Column("tls_fingerprint", sa.String(length=95), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mesh_network")),
        sa.UniqueConstraint("master_mac", name=op.f("uq_mesh_network_master_mac")),
    )
    op.create_table(
        "device",
        sa.Column("id", ID_TYPE, nullable=False),
        sa.Column("network_id", ID_TYPE, nullable=False),
        sa.Column("mac", sa.String(length=17), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("hostname", sa.String(length=255), nullable=True),
        sa.Column("vendor", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("hardware_version", sa.String(length=64), nullable=True),
        sa.Column("firmware_version", sa.String(length=32), nullable=True),
        sa.Column("serial_number", sa.String(length=64), nullable=True),
        sa.Column(
            "device_type",
            _enum("device_type", "router", "repeater", "powerline", "unknown"),
            nullable=False,
        ),
        sa.Column(
            "mesh_role",
            _enum("mesh_role", "master", "repeater", "none", "unknown"),
            nullable=False,
        ),
        sa.Column("tr064_available", sa.Boolean(), nullable=False),
        sa.Column("first_seen", sa.DateTime(), nullable=False),
        sa.Column("last_seen", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["network_id"],
            ["mesh_network.id"],
            name=op.f("fk_device_network_id_mesh_network"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_device")),
        sa.UniqueConstraint("network_id", "mac", name=op.f("uq_device_network_id_mac")),
    )
    with op.batch_alter_table("device", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_device_network_id"), ["network_id"], unique=False)

    op.create_table(
        "measurement",
        sa.Column("id", ID_TYPE, nullable=False),
        sa.Column("network_id", ID_TYPE, nullable=False),
        sa.Column(
            "subject_type",
            _enum("measurement_subject", "network", "device", "radio", "link", "client"),
            nullable=False,
        ),
        sa.Column("subject_key", sa.String(length=64), nullable=False),
        sa.Column("metric", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column(
            "resolution",
            _enum("measurement_resolution", "raw", "hourly"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["network_id"],
            ["mesh_network.id"],
            name=op.f("fk_measurement_network_id_mesh_network"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_measurement")),
    )
    with op.batch_alter_table("measurement", schema=None) as batch_op:
        batch_op.create_index(
            "ix_measurement_series", ["network_id", "subject_key", "metric", "ts"], unique=False
        )
        batch_op.create_index("ix_measurement_ts_resolution", ["ts", "resolution"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("measurement", schema=None) as batch_op:
        batch_op.drop_index("ix_measurement_ts_resolution")
        batch_op.drop_index("ix_measurement_series")
    op.drop_table("measurement")
    with op.batch_alter_table("device", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_device_network_id"))
    op.drop_table("device")
    op.drop_table("mesh_network")
