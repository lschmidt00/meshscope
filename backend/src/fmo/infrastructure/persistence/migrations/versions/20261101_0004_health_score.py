"""Health-Score und Funkmodule: health_score, health_score_component, snapshot_radio,
snapshot_node.supports_5ghz, mesh_link.availability_pct

Revision ID: 0004_health_score
Revises: 0003_placement_hint
Create Date: 2026-11-01 07:14:14.738420+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_health_score"
down_revision: str | None = "0003_placement_hint"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "health_score",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "network_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column(
            "snapshot_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True
        ),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.Column("total", sa.Float(), nullable=False),
        sa.Column(
            "grade",
            sa.Enum(
                "A",
                "B",
                "C",
                "D",
                "F",
                name="health_grade",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("coverage", sa.Float(), nullable=False),
        sa.Column("algorithm_version", sa.String(length=16), nullable=False),
        sa.Column("weights_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["network_id"],
            ["mesh_network.id"],
            name=op.f("fk_health_score_network_id_mesh_network"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["topology_snapshot.id"],
            name=op.f("fk_health_score_snapshot_id_topology_snapshot"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_health_score")),
    )
    with op.batch_alter_table("health_score", schema=None) as batch_op:
        batch_op.create_index(
            "ix_health_score_network_computed", ["network_id", "computed_at"], unique=False
        )

    op.create_table(
        "snapshot_radio",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "snapshot_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column("node_uid", sa.String(length=64), nullable=False),
        sa.Column("interface_uid", sa.String(length=64), nullable=False),
        sa.Column(
            "band",
            sa.Enum(
                "2.4GHz",
                "5GHz",
                "6GHz",
                name="radio_band",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("is_access_point", sa.Boolean(), nullable=False),
        sa.Column("channel", sa.Integer(), nullable=True),
        sa.Column("channel_width_mhz", sa.Integer(), nullable=True),
        sa.Column("channel_utilization", sa.Integer(), nullable=True),
        sa.Column("noise_dbm", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["topology_snapshot.id"],
            name=op.f("fk_snapshot_radio_snapshot_id_topology_snapshot"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_snapshot_radio")),
    )
    with op.batch_alter_table("snapshot_radio", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_snapshot_radio_snapshot_id"), ["snapshot_id"], unique=False
        )

    op.create_table(
        "health_score_component",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column(
            "health_score_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column(
            "category",
            sa.Enum(
                "signal",
                "stability",
                "channel",
                "interference",
                "load",
                "roaming",
                name="health_category",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("coverage", sa.Float(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("findings_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["health_score_id"],
            ["health_score.id"],
            name=op.f("fk_health_score_component_health_score_id_health_score"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_health_score_component")),
    )
    with op.batch_alter_table("health_score_component", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_health_score_component_health_score_id"),
            ["health_score_id"],
            unique=False,
        )

    with op.batch_alter_table("mesh_link", schema=None) as batch_op:
        batch_op.add_column(sa.Column("availability_pct", sa.Integer(), nullable=True))

    with op.batch_alter_table("snapshot_node", schema=None) as batch_op:
        batch_op.add_column(sa.Column("supports_5ghz", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("snapshot_node", schema=None) as batch_op:
        batch_op.drop_column("supports_5ghz")

    with op.batch_alter_table("mesh_link", schema=None) as batch_op:
        batch_op.drop_column("availability_pct")

    with op.batch_alter_table("health_score_component", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_health_score_component_health_score_id"))

    op.drop_table("health_score_component")
    with op.batch_alter_table("snapshot_radio", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_snapshot_radio_snapshot_id"))

    op.drop_table("snapshot_radio")
    with op.batch_alter_table("health_score", schema=None) as batch_op:
        batch_op.drop_index("ix_health_score_network_computed")

    op.drop_table("health_score")
