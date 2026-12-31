"""Add recorded inventory quarantine inspection decisions.

Revision ID: 7f3c2d9a1b60
Revises: c2a6e9f4b801
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa


revision = "7f3c2d9a1b60"
down_revision = "c2a6e9f4b801"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inventory_inspections",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column(
            "inventory_batch_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column(
            "inspected_by_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('released', 'written_off')",
            name="ck_inventory_inspections_decision",
        ),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_inventory_inspections_idempotency_key"
        ),
    )
    op.create_index(
        "ix_inventory_inspections_inventory_batch_id",
        "inventory_inspections",
        ["inventory_batch_id"],
    )


def downgrade():
    op.drop_index(
        "ix_inventory_inspections_inventory_batch_id",
        table_name="inventory_inspections",
    )
    op.drop_table("inventory_inspections")
