"""Create immutable inventory recall events.

Revision ID: a4c8e1d9f207
Revises: 91b7d4c2e6a1
Create Date: 2027-01-01
"""
from alembic import op
import sqlalchemy as sa


revision = "a4c8e1d9f207"
down_revision = "91b7d4c2e6a1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inventory_recalls",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("inventory_batch_id", sa.BigInteger(), sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("recalled_by_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_inventory_recalls_idempotency_key"),
    )
    op.create_index("ix_inventory_recalls_inventory_batch_id", "inventory_recalls", ["inventory_batch_id"])


def downgrade():
    op.drop_index("ix_inventory_recalls_inventory_batch_id", table_name="inventory_recalls")
    op.drop_table("inventory_recalls")
