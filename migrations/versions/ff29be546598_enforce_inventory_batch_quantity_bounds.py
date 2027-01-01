"""Enforce inventory batch quantity bounds.

Revision ID: ff29be546598
Revises: d8f4a2c7b901
"""

from alembic import context, op
import sqlalchemy as sa


revision = "ff29be546598"
down_revision = "d8f4a2c7b901"
branch_labels = None
depends_on = None


CONSTRAINT_NAME = "ck_inventory_batches_remaining_lte_received"


def upgrade():
    if not context.is_offline_mode():
        connection = op.get_bind()

        invalid_count = connection.execute(
            sa.text(
                """
                SELECT COUNT(*)
                FROM inventory_batches
                WHERE quantity_remaining > quantity_received
                """
            )
        ).scalar_one()

        if invalid_count:
            raise RuntimeError(
                "Cannot enforce inventory batch quantity bounds: "
                f"{invalid_count} batch(es) have quantity_remaining "
                "greater than quantity_received. Resolve these records "
                "before retrying the migration."
            )

    with op.batch_alter_table("inventory_batches") as batch_op:
        batch_op.create_check_constraint(
            CONSTRAINT_NAME,
            "quantity_remaining <= quantity_received",
        )


def downgrade():
    with op.batch_alter_table("inventory_batches") as batch_op:
        batch_op.drop_constraint(
            CONSTRAINT_NAME,
            type_="check",
        )