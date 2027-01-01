"""Enforce inventory movement quantity and sign integrity.

Revision ID: a7c91e2f4b63
Revises: ff29be546598
"""

from alembic import context, op
import sqlalchemy as sa


revision = "a7c91e2f4b63"
down_revision = "ff29be546598"
branch_labels = None
depends_on = None


QUANTITY_AFTER_CONSTRAINT = (
    "ck_inventory_movements_quantity_after_nonnegative"
)
MOVEMENT_SIGN_CONSTRAINT = (
    "ck_inventory_movements_sign_matches_type"
)


def upgrade():
    if not context.is_offline_mode():
        connection = op.get_bind()

        negative_balance_count = connection.execute(
            sa.text(
                """
                SELECT COUNT(*)
                FROM inventory_movements
                WHERE quantity_after < 0
                """
            )
        ).scalar_one()

        invalid_sign_count = connection.execute(
            sa.text(
                """
                SELECT COUNT(*)
                FROM inventory_movements
                WHERE NOT (
                    (
                        movement_type IN (
                            'receipt',
                            'customer_return',
                            'reversal'
                        )
                        AND quantity_delta > 0
                    )
                    OR (
                        movement_type IN (
                            'sale',
                            'supplier_return',
                            'write_off'
                        )
                        AND quantity_delta < 0
                    )
                    OR movement_type = 'adjustment'
                )
                """
            )
        ).scalar_one()

        if negative_balance_count or invalid_sign_count:
            raise RuntimeError(
                "Cannot enforce inventory movement integrity: "
                f"{negative_balance_count} movement(s) have a negative "
                "quantity_after and "
                f"{invalid_sign_count} movement(s) have an invalid "
                "movement-type/sign combination. Inspect and resolve "
                "these records before retrying the migration."
            )

    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.create_check_constraint(
            QUANTITY_AFTER_CONSTRAINT,
            "quantity_after >= 0",
        )
        batch_op.create_check_constraint(
            MOVEMENT_SIGN_CONSTRAINT,
            "("
            "("
            "movement_type IN ('receipt', 'customer_return', 'reversal') "
            "AND quantity_delta > 0"
            ") OR ("
            "movement_type IN ('sale', 'supplier_return', 'write_off') "
            "AND quantity_delta < 0"
            ") OR movement_type = 'adjustment'"
            ")",
        )


def downgrade():
    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.drop_constraint(
            MOVEMENT_SIGN_CONSTRAINT,
            type_="check",
        )
        batch_op.drop_constraint(
            QUANTITY_AFTER_CONSTRAINT,
            type_="check",
        )