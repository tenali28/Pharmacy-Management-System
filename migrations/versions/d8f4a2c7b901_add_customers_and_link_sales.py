
"""Add customer records and optional customer links to sales.

Revision ID: d8f4a2c7b901
Revises: b7d2e4a6c901, c2a6e9f4b801
"""

from alembic import op
import sqlalchemy as sa


revision = "d8f4a2c7b901"
down_revision = ("b7d2e4a6c901", "c2a6e9f4b801")
branch_labels = None
depends_on = None


ID_TYPE = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade():
    op.create_table(
        "customers",
        sa.Column("id", ID_TYPE, primary_key=True, autoincrement=True),
        sa.Column("customer_code", sa.String(length=40), nullable=False),
        sa.Column("full_name", sa.String(length=180), nullable=False),
        sa.Column("phone", sa.String(length=30), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("address_line", sa.String(length=255), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("state_region", sa.String(length=100), nullable=True),
        sa.Column("postal_code", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(full_name)) > 0",
            name="ck_customers_full_name_nonempty",
        ),
        sa.UniqueConstraint(
            "customer_code",
            name="uq_customers_customer_code",
        ),
    )

    op.create_index(
        "ix_customers_full_name",
        "customers",
        ["full_name"],
    )
    op.create_index(
        "ix_customers_phone",
        "customers",
        ["phone"],
    )
    op.create_index(
        "ix_customers_email",
        "customers",
        ["email"],
    )
    op.create_index(
        "ix_customers_is_active",
        "customers",
        ["is_active"],
    )

    with op.batch_alter_table("sales") as batch_op:
        batch_op.add_column(
            sa.Column("customer_id", ID_TYPE, nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_sales_customer_id_customers",
            "customers",
            ["customer_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index(
            "ix_sales_customer_id",
            ["customer_id"],
            unique=False,
        )


def downgrade():
    with op.batch_alter_table("sales") as batch_op:
        batch_op.drop_index("ix_sales_customer_id")
        batch_op.drop_constraint(
            "fk_sales_customer_id_customers",
            type_="foreignkey",
        )
        batch_op.drop_column("customer_id")

    op.drop_index("ix_customers_is_active", table_name="customers")
    op.drop_index("ix_customers_email", table_name="customers")
    op.drop_index("ix_customers_phone", table_name="customers")
    op.drop_index("ix_customers_full_name", table_name="customers")
    op.drop_table("customers")
