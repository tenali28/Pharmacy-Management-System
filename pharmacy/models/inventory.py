"""Procurement, batch inventory, and stock ledger models.

Stock-changing services must update a batch balance and append its movement in
one database transaction. These models intentionally do not expose mutation
helpers that could bypass that service boundary.
"""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import event

from ..extensions import db


ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class PurchaseOrder(db.Model):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('draft', 'submitted', 'partially_received', 'received', 'cancelled')",
            name="ck_purchase_orders_status",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    order_number = db.Column(db.String(40), nullable=False, unique=True)
    supplier_id = db.Column(
        ID_TYPE,
        db.ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(24), nullable=False, default="draft")
    ordered_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    expected_at = db.Column(db.DateTime(timezone=True))
    notes = db.Column(db.Text)
    created_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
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

    supplier = db.relationship("Supplier")
    lines = db.relationship(
        "PurchaseOrderLine",
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class PurchaseOrderLine(db.Model):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        db.CheckConstraint(
            "quantity_ordered > 0",
            name="ck_purchase_order_lines_quantity_positive",
        ),
        db.CheckConstraint(
            "unit_cost >= 0",
            name="ck_purchase_order_lines_unit_cost_nonnegative",
        ),
        db.UniqueConstraint(
            "purchase_order_id",
            "line_number",
            name="uq_purchase_order_lines_number",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    purchase_order_id = db.Column(
        ID_TYPE,
        db.ForeignKey("purchase_orders.id", ondelete="CASCADE"),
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
    quantity_ordered = db.Column(db.Numeric(12, 3), nullable=False)
    unit_cost = db.Column(
        db.Numeric(12, 4),
        nullable=False,
        default=Decimal("0.0000"),
    )

    purchase_order = db.relationship("PurchaseOrder", back_populates="lines")
    medicine = db.relationship("Medicine")


class GoodsReceipt(db.Model):
    __tablename__ = "goods_receipts"

    id = db.Column(ID_TYPE, primary_key=True)
    receipt_number = db.Column(db.String(40), nullable=False, unique=True)
    purchase_order_id = db.Column(
        ID_TYPE,
        db.ForeignKey("purchase_orders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    supplier_invoice_number = db.Column(db.String(80))
    received_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    received_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    notes = db.Column(db.Text)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    lines = db.relationship(
        "GoodsReceiptLine",
        back_populates="goods_receipt",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    purchase_order = db.relationship("PurchaseOrder")


class GoodsReceiptLine(db.Model):
    __tablename__ = "goods_receipt_lines"
    __table_args__ = (
        db.CheckConstraint(
            "quantity_received > 0",
            name="ck_goods_receipt_lines_quantity_positive",
        ),
        db.CheckConstraint(
            "unit_cost >= 0",
            name="ck_goods_receipt_lines_cost_nonnegative",
        ),
        db.UniqueConstraint(
            "goods_receipt_id",
            "line_number",
            name="uq_goods_receipt_lines_number",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    goods_receipt_id = db.Column(
        ID_TYPE,
        db.ForeignKey("goods_receipts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purchase_order_line_id = db.Column(
        ID_TYPE,
        db.ForeignKey("purchase_order_lines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    line_number = db.Column(db.Integer, nullable=False)
    batch_number = db.Column(db.String(80), nullable=False)
    manufacture_date = db.Column(db.Date)
    expiry_date = db.Column(db.Date, nullable=False, index=True)
    quantity_received = db.Column(db.Numeric(12, 3), nullable=False)
    unit_cost = db.Column(db.Numeric(12, 4), nullable=False)

    goods_receipt = db.relationship("GoodsReceipt", back_populates="lines")
    purchase_order_line = db.relationship("PurchaseOrderLine")


class InventoryBatch(db.Model):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        db.CheckConstraint(
            "quantity_received > 0",
            name="ck_inventory_batches_received_positive",
        ),
        db.CheckConstraint(
            "quantity_remaining >= 0",
            name="ck_inventory_batches_remaining_nonnegative",
        ),
        db.CheckConstraint(
            "quantity_remaining <= quantity_received",
            name="ck_inventory_batches_remaining_lte_received",
        ),
        db.CheckConstraint(
            "unit_cost >= 0",
            name="ck_inventory_batches_cost_nonnegative",
        ),
        db.CheckConstraint(
            "selling_price >= 0",
            name="ck_inventory_batches_price_nonnegative",
        ),
        db.CheckConstraint(
            "status IN ('available', 'quarantined', 'recalled', 'depleted', 'expired')",
            name="ck_inventory_batches_status",
        ),
        db.UniqueConstraint(
            "medicine_id",
            "batch_number",
            name="uq_inventory_batches_medicine_batch",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    medicine_id = db.Column(
        ID_TYPE,
        db.ForeignKey("medicines.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    goods_receipt_line_id = db.Column(
        ID_TYPE,
        db.ForeignKey("goods_receipt_lines.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    batch_number = db.Column(db.String(80), nullable=False)
    manufacture_date = db.Column(db.Date)
    expiry_date = db.Column(db.Date, nullable=False, index=True)
    quantity_received = db.Column(db.Numeric(12, 3), nullable=False)
    quantity_remaining = db.Column(db.Numeric(12, 3), nullable=False)
    unit_cost = db.Column(db.Numeric(12, 4), nullable=False)
    selling_price = db.Column(db.Numeric(12, 4), nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="available",
        index=True,
    )
    received_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    medicine = db.relationship("Medicine")
    receipt_line = db.relationship("GoodsReceiptLine")


class InventoryInspection(db.Model):
    """Recorded quarantine and disposition decisions for an inventory batch."""

    __tablename__ = "inventory_inspections"
    __table_args__ = (
        db.CheckConstraint(
            "decision IN ('quarantined', 'released', 'written_off')",
            name="ck_inventory_inspections_decision",
        ),
        db.UniqueConstraint(
            "idempotency_key",
            name="uq_inventory_inspections_idempotency_key",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    inventory_batch_id = db.Column(
        ID_TYPE,
        db.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    decision = db.Column(db.String(20), nullable=False)
    reason = db.Column(db.String(255), nullable=False)
    idempotency_key = db.Column(db.String(100), nullable=False)
    inspected_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    inventory_batch = db.relationship("InventoryBatch")
    inspected_by = db.relationship("User")


class InventoryMovement(db.Model):
    """Append-only record of a stock balance change."""

    __tablename__ = "inventory_movements"
    __table_args__ = (
        db.CheckConstraint(
            "quantity_delta <> 0",
            name="ck_inventory_movements_delta_nonzero",
        ),
        db.CheckConstraint(
            "movement_type IN ('receipt', 'sale', 'customer_return', "
            "'supplier_return', 'adjustment', 'write_off', 'reversal')",
            name="ck_inventory_movements_type",
        ),
        db.CheckConstraint(
            "quantity_after >= 0",
            name="ck_inventory_movements_quantity_after_nonnegative",
        ),
        db.CheckConstraint(
            "("
            "movement_type IN ('receipt', 'customer_return', 'reversal') "
            "AND quantity_delta > 0"
            ") OR ("
            "movement_type IN ('sale', 'supplier_return', 'write_off') "
            "AND quantity_delta < 0"
            ") OR movement_type = 'adjustment'",
            name="ck_inventory_movements_sign_matches_type",
        ),
        db.Index(
            "ix_inventory_movements_batch_created",
            "inventory_batch_id",
            "created_at",
        ),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    inventory_batch_id = db.Column(
        ID_TYPE,
        db.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reverses_movement_id = db.Column(
        ID_TYPE,
        db.ForeignKey("inventory_movements.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    movement_type = db.Column(db.String(24), nullable=False)
    quantity_delta = db.Column(db.Numeric(12, 3), nullable=False)
    quantity_after = db.Column(db.Numeric(12, 3), nullable=False)
    reference_type = db.Column(db.String(40), nullable=False)
    reference_id = db.Column(ID_TYPE, nullable=False)
    idempotency_key = db.Column(db.String(100), unique=True)
    reason = db.Column(db.String(255))
    created_by_id = db.Column(
        ID_TYPE,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    inventory_batch = db.relationship("InventoryBatch")
    reverses_movement = db.relationship(
        "InventoryMovement",
        remote_side=[id],
        foreign_keys=[reverses_movement_id],
        back_populates="reversal_movements",
    )
    reversal_movements = db.relationship(
        "InventoryMovement",
        foreign_keys=[reverses_movement_id],
        back_populates="reverses_movement",
    )
    created_by = db.relationship("User")


@event.listens_for(InventoryMovement, "before_update")
def prevent_inventory_movement_update(mapper, connection, target):
    """Prevent ordinary ORM updates to persisted inventory movements."""
    raise ValueError(
        "Inventory movements are immutable and cannot be updated."
    )


@event.listens_for(InventoryMovement, "before_delete")
def prevent_inventory_movement_delete(mapper, connection, target):
    """Prevent ordinary ORM deletion of persisted inventory movements."""
    raise ValueError(
        "Inventory movements are immutable and cannot be deleted."
    )