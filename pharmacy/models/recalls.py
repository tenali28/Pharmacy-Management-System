"""Immutable batch recall event model."""
from datetime import datetime, timezone

from ..extensions import db

ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class InventoryRecall(db.Model):
    __tablename__ = "inventory_recalls"
    __table_args__ = (
        db.UniqueConstraint("idempotency_key", name="uq_inventory_recalls_idempotency_key"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    inventory_batch_id = db.Column(
        ID_TYPE, db.ForeignKey("inventory_batches.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    reason = db.Column(db.String(255), nullable=False)
    idempotency_key = db.Column(db.String(100), nullable=False)
    recalled_by_id = db.Column(
        ID_TYPE, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    inventory_batch = db.relationship("InventoryBatch")
    recalled_by = db.relationship("User")
