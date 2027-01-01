"""Allow inventory quarantine-entry events in inspection history.

Revision ID: 91b7d4c2e6a1
Revises: 7f3c2d9a1b60
Create Date: 2027-01-01
"""
from alembic import op


revision = "91b7d4c2e6a1"
down_revision = "7f3c2d9a1b60"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("inventory_inspections") as batch_op:
        batch_op.drop_constraint("ck_inventory_inspections_decision", type_="check")
        batch_op.create_check_constraint(
            "ck_inventory_inspections_decision",
            "decision IN ('quarantined', 'released', 'written_off')",
        )


def downgrade():
    with op.batch_alter_table("inventory_inspections") as batch_op:
        batch_op.drop_constraint("ck_inventory_inspections_decision", type_="check")
        batch_op.create_check_constraint(
            "ck_inventory_inspections_decision",
            "decision IN ('released', 'written_off')",
        )
