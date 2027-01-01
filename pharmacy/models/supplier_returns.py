"""Supplier stock-return records."""
from datetime import datetime, timezone

from ..extensions import db

ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class SupplierReturn(db.Model):
    __tablename__ = "supplier_returns"
    __table_args__ = (
        db.CheckConstraint("quantity > 0", name="ck_supplier_returns_quantity_positive"),
        db.UniqueConstraint("idempotency_key", name="uq_supplier_returns_idempotency_key"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    inventory_batch_id = db.Column(
        ID_TYPE, db.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    supplier_id = db.Column(
        ID_TYPE, db.ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    quantity = db.Column(db.Numeric(12, 3), nullable=False)
    return_reference = db.Column(db.String(80))
    reason = db.Column(db.String(255), nullable=False)
    idempotency_key = db.Column(db.String(100), nullable=False)
    processed_by_id = db.Column(
        ID_TYPE, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    inventory_batch = db.relationship("InventoryBatch")
    supplier = db.relationship("Supplier")
    processed_by = db.relationship("User")
