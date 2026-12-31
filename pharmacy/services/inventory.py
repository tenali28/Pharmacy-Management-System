"""Transactional inventory operations.

Callers own the surrounding transaction and must commit or roll back. Every
successful stock balance change appends a corresponding movement in the same
transaction. These functions deliberately never commit on the caller's behalf.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from ..extensions import db
from ..models import GoodsReceiptLine, InventoryBatch, InventoryMovement


class InventoryOperationError(ValueError):
    """A requested inventory operation violates a domain rule."""


class IdempotencyConflict(InventoryOperationError):
    """An idempotency key was reused for a different operation."""


def _quantity(value):
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise InventoryOperationError("Quantity must be a valid decimal.") from None
    if not quantity.is_finite():
        raise InventoryOperationError("Quantity must be finite.")
    return quantity.quantize(Decimal("0.001"))


def _existing_idempotent_movement(key, movement_type, reference_type, reference_id, delta):
    if not key:
        return None
    existing = db.session.scalar(
        select(InventoryMovement).where(InventoryMovement.idempotency_key == key)
    )
    if existing is None:
        return None
    if (
        existing.movement_type != movement_type
        or existing.reference_type != reference_type
        or existing.reference_id != reference_id
        or existing.quantity_delta != delta
    ):
        raise IdempotencyConflict("Idempotency key has already been used for another operation.")
    return existing


def receive_goods_receipt_line(
    *, receipt_line_id, created_by_id, selling_price, idempotency_key
):
    """Create one batch from a posted receipt line and append its receipt movement.

    The caller must first validate/transition the parent receipt and order. The
    unique receipt-line FK and idempotency key prevent duplicate batch posting.
    """
    line = db.session.execute(
        select(GoodsReceiptLine)
        .where(GoodsReceiptLine.id == receipt_line_id)
        .with_for_update()
    ).scalar_one_or_none()
    if line is None:
        raise InventoryOperationError("Goods receipt line does not exist.")

    existing = _existing_idempotent_movement(
        idempotency_key, "receipt", "goods_receipt_line", line.id,
        line.quantity_received,
    )
    if existing is not None:
        existing_batch = db.session.get(InventoryBatch, existing.inventory_batch_id)
        requested_price = Decimal(str(selling_price))
        if existing_batch.selling_price != requested_price:
            raise IdempotencyConflict("Idempotency key was reused with a different selling price.")
        return existing_batch

    prior_batch = db.session.scalar(
        select(InventoryBatch).where(InventoryBatch.goods_receipt_line_id == line.id)
    )
    if prior_batch is not None:
        raise IdempotencyConflict("This receipt line has already created an inventory batch.")

    if line.expiry_date < date.today():
        raise InventoryOperationError("Expired stock cannot be received into available inventory.")
    price = Decimal(str(selling_price))
    if not price.is_finite() or price < 0:
        raise InventoryOperationError("Selling price must be a finite, non-negative amount.")

    batch = InventoryBatch(
        medicine_id=line.purchase_order_line.medicine_id,
        goods_receipt_line_id=line.id,
        batch_number=line.batch_number,
        manufacture_date=line.manufacture_date,
        expiry_date=line.expiry_date,
        quantity_received=line.quantity_received,
        quantity_remaining=line.quantity_received,
        unit_cost=line.unit_cost,
        selling_price=price,
        status="available",
    )
    db.session.add(batch)
    db.session.flush()

    movement = InventoryMovement(
        inventory_batch_id=batch.id,
        movement_type="receipt",
        quantity_delta=line.quantity_received,
        quantity_after=batch.quantity_remaining,
        reference_type="goods_receipt_line",
        reference_id=line.id,
        idempotency_key=idempotency_key,
        created_by_id=created_by_id,
        reason="Goods receipt posted",
    )
    db.session.add(movement)
    db.session.flush()
    return batch


def adjust_batch_quantity(
    *, batch_id, quantity_delta, created_by_id, reason, idempotency_key,
    movement_type="adjustment",
):
    """Apply a positive/negative stock adjustment with a matching ledger entry."""
    delta = _quantity(quantity_delta)
    if delta == 0:
        raise InventoryOperationError("Adjustment quantity cannot be zero.")
    if movement_type not in {"adjustment", "write_off", "supplier_return", "reversal"}:
        raise InventoryOperationError("Unsupported stock adjustment movement type.")
    if not reason or not reason.strip():
        raise InventoryOperationError("A reason is required for stock adjustments.")

    existing = _existing_idempotent_movement(
        idempotency_key, movement_type, "inventory_adjustment", batch_id, delta
    )
    if existing is not None:
        if existing.reason != reason.strip():
            raise IdempotencyConflict("Idempotency key was reused with a different adjustment reason.")
        return db.session.get(InventoryBatch, batch_id)

    batch = db.session.execute(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .with_for_update()
    ).scalar_one_or_none()
    if batch is None:
        raise InventoryOperationError("Inventory batch does not exist.")
    if batch.status in {"recalled", "quarantined", "expired"} and delta < 0:
        # Reducing restricted stock is permitted only as a documented write-off
        # or supplier return; an ordinary adjustment is not.
        if movement_type not in {"write_off", "supplier_return"}:
            raise InventoryOperationError("Restricted stock requires write-off or supplier-return handling.")

    new_balance = batch.quantity_remaining + delta
    if new_balance < 0:
        raise InventoryOperationError("Adjustment would make batch stock negative.")
    if new_balance > batch.quantity_received:
        raise InventoryOperationError("Adjustment cannot increase stock above the received quantity.")

    batch.quantity_remaining = new_balance
    if new_balance == 0:
        batch.status = "depleted"
    elif batch.status == "depleted" and batch.expiry_date >= date.today():
        batch.status = "available"
    elif batch.expiry_date < date.today():
        batch.status = "expired"

    db.session.add(InventoryMovement(
        inventory_batch_id=batch.id,
        movement_type=movement_type,
        quantity_delta=delta,
        quantity_after=new_balance,
        reference_type="inventory_adjustment",
        reference_id=batch.id,
        idempotency_key=idempotency_key,
        reason=reason.strip(),
        created_by_id=created_by_id,
    ))
    db.session.flush()
    return batch
