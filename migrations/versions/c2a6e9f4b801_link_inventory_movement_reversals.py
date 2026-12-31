"""Add explicit links from inventory reversals to original movements.

Revision ID: c2a6e9f4b801
Revises: 3e666af5cb47
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa


revision = "c2a6e9f4b801"
down_revision = "3e666af5cb47"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.add_column(
            sa.Column("reverses_movement_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_inventory_movements_reverses_movement_id_inventory_movements",
            "inventory_movements",
            ["reverses_movement_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index(
            "ix_inventory_movements_reverses_movement_id",
            ["reverses_movement_id"],
            unique=False,
        )


def downgrade():
    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.drop_index("ix_inventory_movements_reverses_movement_id")
        batch_op.drop_constraint(
            "fk_inventory_movements_reverses_movement_id_inventory_movements",
            type_="foreignkey",
        )
        batch_op.drop_column("reverses_movement_id")
