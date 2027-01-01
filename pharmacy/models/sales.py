
"""Point-of-sale transactions and immutable commercial snapshots."""

from datetime import datetime, timezone
from decimal import Decimal

from ..extensions import db


ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class Sale(db.Model):
    __tablename__ = "sales"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('draft', 'posted', 'voided')",
            name="ck_sales_status",
        ),
        db.CheckConstraint("subtotal >= 0", name="ck_sales_subtotal_nonnegative"),
        db.CheckConstraint("discount_amount >= 0", name="ck_sales_discount_nonnegative"),
        db.CheckConstraint("tax_amount >= 0", name="ck_sales_tax_nonnegative"),
        db.CheckConstraint("total_amount >= 0", name="ck_sales_total_nonnegative"),
        db.CheckConstraint(
            "discount_amount <= subtotal",
            name="ck_sales_discount_lte_subtotal",
        ),
        db.CheckConstraint(
            "total_amount = subtotal - discount_amount + tax_amount",
            name="ck_sales_total_matches_components",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    sale_number = db.Column(db.String(40), nullable=False, unique=True)
    idempotency_key = db.Column(db.String(100), nullable=False, unique=True)
    status = db.Column(db.String(20), nullable=False, default="draft", index=True)
    cashier_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id = db.Column(
        ID_TYPE,
        db.ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    sold_at = db.Column(db.DateTime(timezone=True))
    currency_code = db.Column(db.String(3), nullable=False, default="INR")
    subtotal = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    discount_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    notes = db.Column(db.String(500))
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    cashier = db.relationship("User")
    customer = db.relationship("Customer", back_populates="sales")
    lines = db.relationship(
        "SaleLine",
        back_populates="sale",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    payments = db.relationship(
        "Payment",
        back_populates="sale",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class SaleLine(db.Model):
    __tablename__ = "sale_lines"
    __table_args__ = (
        db.CheckConstraint("quantity > 0", name="ck_sale_lines_quantity_positive"),
        db.CheckConstraint(
            "unit_price >= 0",
            name="ck_sale_lines_unit_price_nonnegative",
        ),
        db.CheckConstraint(
            "unit_cost >= 0",
            name="ck_sale_lines_unit_cost_nonnegative",
        ),
        db.CheckConstraint(
            "line_total >= 0",
            name="ck_sale_lines_total_nonnegative",
        ),
        db.UniqueConstraint("sale_id", "line_number", name="uq_sale_lines_number"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    sale_id = db.Column(
        ID_TYPE,
        db.ForeignKey("sales.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    line_number = db.Column(db.Integer, nullable=False)
    medicine_id = db.Column(
        ID_TYPE,
        db.ForeignKey("medicines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    medicine_name_snapshot = db.Column(db.String(180), nullable=False)
    sku_snapshot = db.Column(db.String(64))
    quantity = db.Column(db.Numeric(12, 3), nullable=False)
    unit_price = db.Column(db.Numeric(12, 4), nullable=False)
    unit_cost = db.Column(db.Numeric(12, 4), nullable=False)
    line_total = db.Column(db.Numeric(14, 2), nullable=False)

    sale = db.relationship("Sale", back_populates="lines")
    medicine = db.relationship("Medicine")
    allocations = db.relationship(
        "SaleLineAllocation",
        back_populates="sale_line",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class SaleLineAllocation(db.Model):
    """Batch-specific cost/price snapshot corresponding to a stock movement."""

    __tablename__ = "sale_line_allocations"
    __table_args__ = (
        db.CheckConstraint(
            "quantity > 0",
            name="ck_sale_line_allocations_quantity_positive",
        ),
        db.CheckConstraint(
            "unit_cost >= 0",
            name="ck_sale_line_allocations_cost_nonnegative",
        ),
        db.CheckConstraint(
            "unit_price >= 0",
            name="ck_sale_line_allocations_price_nonnegative",
        ),
        db.UniqueConstraint(
            "sale_line_id",
            "inventory_batch_id",
            name="uq_sale_line_allocations_batch",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    sale_line_id = db.Column(
        ID_TYPE,
        db.ForeignKey("sale_lines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    inventory_batch_id = db.Column(
        ID_TYPE,
        db.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity = db.Column(db.Numeric(12, 3), nullable=False)
    unit_cost = db.Column(db.Numeric(12, 4), nullable=False)
    unit_price = db.Column(db.Numeric(12, 4), nullable=False)

    sale_line = db.relationship("SaleLine", back_populates="allocations")
    inventory_batch = db.relationship("InventoryBatch")


class Payment(db.Model):
    __tablename__ = "payments"
    __table_args__ = (
        db.CheckConstraint(
            "payment_method IN ('cash', 'card', 'upi', 'bank_transfer', 'other')",
            name="ck_payments_method",
        ),
        db.CheckConstraint(
            "status IN ('captured', 'voided', 'refund_pending', 'partially_refunded', 'refunded')",
            name="ck_payments_status",
        ),
        db.CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    sale_id = db.Column(
        ID_TYPE,
        db.ForeignKey("sales.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payment_reference = db.Column(db.String(100), unique=True)
    payment_method = db.Column(db.String(24), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="captured")
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    currency_code = db.Column(db.String(3), nullable=False, default="INR")
    received_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    received_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    sale = db.relationship("Sale", back_populates="payments")
    received_by = db.relationship("User")


class CustomerReturn(db.Model):
    """Posted customer return; corrections are recorded as separate events."""

    __tablename__ = "customer_returns"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('posted', 'voided')",
            name="ck_customer_returns_status",
        ),
        db.CheckConstraint(
            "refund_total >= 0",
            name="ck_customer_returns_refund_nonnegative",
        ),
        db.UniqueConstraint("return_number", name="uq_customer_returns_number"),
        db.UniqueConstraint(
            "idempotency_key",
            name="uq_customer_returns_idempotency",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    return_number = db.Column(db.String(40), nullable=False)
    idempotency_key = db.Column(db.String(100), nullable=False)
    sale_id = db.Column(
        ID_TYPE,
        db.ForeignKey("sales.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    processed_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status = db.Column(db.String(20), nullable=False, default="posted")
    reason = db.Column(db.String(255), nullable=False)
    refund_total = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    sale = db.relationship("Sale")
    processed_by = db.relationship("User")
    lines = db.relationship(
        "CustomerReturnLine",
        back_populates="customer_return",
        lazy="selectin",
    )


class CustomerReturnLine(db.Model):
    __tablename__ = "customer_return_lines"
    __table_args__ = (
        db.CheckConstraint(
            "quantity > 0",
            name="ck_customer_return_lines_quantity_positive",
        ),
        db.CheckConstraint(
            "refund_amount >= 0",
            name="ck_customer_return_lines_refund_nonnegative",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    customer_return_id = db.Column(
        ID_TYPE,
        db.ForeignKey("customer_returns.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sale_line_allocation_id = db.Column(
        ID_TYPE,
        db.ForeignKey("sale_line_allocations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    inventory_batch_id = db.Column(
        ID_TYPE,
        db.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity = db.Column(db.Numeric(12, 3), nullable=False)
    refund_amount = db.Column(db.Numeric(14, 2), nullable=False)
    restocked = db.Column(db.Boolean, nullable=False, default=False)

    customer_return = db.relationship(
        "CustomerReturn",
        back_populates="lines",
    )
    sale_line_allocation = db.relationship("SaleLineAllocation")
    inventory_batch = db.relationship("InventoryBatch")


class Refund(db.Model):
    """A refund record tied to the original captured payment."""

    __tablename__ = "refunds"
    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_refunds_amount_positive"),
        db.CheckConstraint(
            "status IN ('pending', 'processed', 'failed', 'reversed')",
            name="ck_refunds_status",
        ),
        db.UniqueConstraint(
            "idempotency_key",
            name="uq_refunds_idempotency",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    customer_return_id = db.Column(
        ID_TYPE,
        db.ForeignKey("customer_returns.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payment_id = db.Column(
        ID_TYPE,
        db.ForeignKey("payments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    idempotency_key = db.Column(db.String(100), nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    gateway_reference = db.Column(db.String(120))
    failure_reason = db.Column(db.String(255))
    processed_at = db.Column(db.DateTime(timezone=True))
    processed_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    payment = db.relationship("Payment")
    customer_return = db.relationship("CustomerReturn")
    processed_by = db.relationship("User")
