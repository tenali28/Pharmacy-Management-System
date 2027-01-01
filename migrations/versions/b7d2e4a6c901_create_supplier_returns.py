"""Create supplier return records.

Revision ID: b7d2e4a6c901
Revises: a4c8e1d9f207
"""
from alembic import op
import sqlalchemy as sa

revision = "b7d2e4a6c901"
down_revision = "a4c8e1d9f207"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "supplier_returns",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("inventory_batch_id", sa.BigInteger(), sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("supplier_id", sa.BigInteger(), sa.ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("return_reference", sa.String(80)),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("processed_by_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_supplier_returns_quantity_positive"),
        sa.UniqueConstraint("idempotency_key", name="uq_supplier_returns_idempotency_key"),
    )
    op.create_index("ix_supplier_returns_inventory_batch_id", "supplier_returns", ["inventory_batch_id"])
    op.create_index("ix_supplier_returns_supplier_id", "supplier_returns", ["supplier_id"])


def downgrade():
    op.drop_index("ix_supplier_returns_supplier_id", table_name="supplier_returns")
    op.drop_index("ix_supplier_returns_inventory_batch_id", table_name="supplier_returns")
    op.drop_table("supplier_returns")
