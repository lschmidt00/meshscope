"""Topologie-Snapshots: topology_snapshot, snapshot_node, mesh_link

Revision ID: 0002_topology
Revises: 0001_initial
Create Date: 2026-10-31 23:15:30.264506+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_topology"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "topology_snapshot",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "network_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column("captured_at", sa.DateTime(), nullable=False),
        sa.Column("structure_hash", sa.String(length=64), nullable=False),
        sa.Column("root_uid", sa.String(length=64), nullable=True),
        sa.Column("mesh_available", sa.Boolean(), nullable=False),
        sa.Column("node_count", sa.Integer(), nullable=False),
        sa.Column("infrastructure_count", sa.Integer(), nullable=False),
        sa.Column("link_count", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["network_id"],
            ["mesh_network.id"],
            name=op.f("fk_topology_snapshot_network_id_mesh_network"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topology_snapshot")),
    )
    with op.batch_alter_table("topology_snapshot", schema=None) as batch_op:
        batch_op.create_index(
            "ix_topology_snapshot_network_captured", ["network_id", "captured_at"], unique=False
        )

    op.create_table(
        "snapshot_node",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "snapshot_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column("device_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True),
        sa.Column("uid", sa.String(length=64), nullable=False),
        sa.Column("mac", sa.String(length=17), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("firmware_version", sa.String(length=32), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column(
            "node_kind",
            sa.Enum(
                "mesh_master",
                "mesh_repeater",
                "avm_router",
                "repeater",
                "powerline",
                "client",
                name="node_kind",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "device_type",
            sa.Enum(
                "router",
                "repeater",
                "powerline",
                "unknown",
                name="snapshot_device_type",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "mesh_role",
            sa.Enum(
                "master",
                "repeater",
                "none",
                "unknown",
                name="snapshot_mesh_role",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("is_meshed", sa.Boolean(), nullable=False),
        sa.Column("parent_uid", sa.String(length=64), nullable=True),
        sa.Column("hops", sa.Integer(), nullable=True),
        sa.Column("uplink_uid", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["device.id"],
            name=op.f("fk_snapshot_node_device_id_device"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["topology_snapshot.id"],
            name=op.f("fk_snapshot_node_snapshot_id_topology_snapshot"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_snapshot_node")),
        sa.UniqueConstraint("snapshot_id", "uid", name=op.f("uq_snapshot_node_snapshot_id_uid")),
    )
    with op.batch_alter_table("snapshot_node", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_snapshot_node_snapshot_id"), ["snapshot_id"], unique=False
        )

    op.create_table(
        "mesh_link",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "snapshot_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column("uid", sa.String(length=64), nullable=False),
        sa.Column(
            "source_node_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column(
            "target_node_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column(
            "medium",
            sa.Enum(
                "lan",
                "wlan",
                "plc",
                "unknown",
                name="link_medium",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "band",
            sa.Enum(
                "2.4GHz",
                "5GHz",
                "6GHz",
                name="wifi_band",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column("rate_rx_mbps", sa.Float(), nullable=True),
        sa.Column("rate_tx_mbps", sa.Float(), nullable=True),
        sa.Column("max_rate_rx_mbps", sa.Float(), nullable=True),
        sa.Column("max_rate_tx_mbps", sa.Float(), nullable=True),
        sa.Column("signal_dbm", sa.Integer(), nullable=True),
        sa.Column("is_backhaul", sa.Boolean(), nullable=False),
        sa.Column("is_uplink", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["topology_snapshot.id"],
            name=op.f("fk_mesh_link_snapshot_id_topology_snapshot"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_node_id"],
            ["snapshot_node.id"],
            name=op.f("fk_mesh_link_source_node_id_snapshot_node"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_node_id"],
            ["snapshot_node.id"],
            name=op.f("fk_mesh_link_target_node_id_snapshot_node"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mesh_link")),
    )
    with op.batch_alter_table("mesh_link", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_mesh_link_snapshot_id"), ["snapshot_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("mesh_link", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_mesh_link_snapshot_id"))

    op.drop_table("mesh_link")
    with op.batch_alter_table("snapshot_node", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_snapshot_node_snapshot_id"))

    op.drop_table("snapshot_node")
    with op.batch_alter_table("topology_snapshot", schema=None) as batch_op:
        batch_op.drop_index("ix_topology_snapshot_network_captured")

    op.drop_table("topology_snapshot")
