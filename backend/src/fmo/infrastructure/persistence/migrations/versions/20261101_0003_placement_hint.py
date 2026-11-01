"""AVM-Standortbewertung je Verbindung: mesh_link.placement_hint

Revision ID: 0003_placement_hint
Revises: 0002_topology
Create Date: 2026-10-31 23:31:58.196669+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_placement_hint"
down_revision: str | None = "0002_topology"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("mesh_link", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "placement_hint",
                sa.Enum(
                    "ok",
                    "too_far",
                    "too_close",
                    name="placement_hint",
                    native_enum=False,
                    create_constraint=True,
                ),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("mesh_link", schema=None) as batch_op:
        # Der CHECK-Constraint des Enums muss vor der Spalte entfernt werden (SQLite-Batch).
        batch_op.drop_constraint(op.f("ck_mesh_link_placement_hint"), type_="check")
        batch_op.drop_column("placement_hint")
