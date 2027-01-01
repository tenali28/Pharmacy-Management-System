"""Transactional supplier returns from received inventory batches."""
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from ..extensions import db
from ..models import InventoryBatch, InventoryMovement, SupplierReturn
from .audit import record_audit_event
from .inventory import IdempotencyConflict, InventoryOperationError


def _return_quantity(value):
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise InventoryOperationError("Supplier-return quantity must be a valid decimal.") from None
    if not quantity.is_finite() or quantity <= 0:
        raise InventoryOperationError("Supplier-return quantity must be greater than zero.")
    if quantity != quantity.quantize(Decimal("0.001")):
        raise InventoryOperationError("Supplier-return quantity supports at most three decimal places.")
    return quantity


def process_supplier_return(
    *, batch_id, quantity, processed_by_id, reason,
    idempotency_key, return_reference=None,
):
    """Return stock to the batch's original supplier and append a negative movement.

    The supplier is derived from the batch's goods receipt; callers cannot
    redirect stock to an unrelated supplier. The caller owns commit/rollback.
    """
    amount = _return_quantity(quantity)
    reason = str(reason or "").strip()
    key = str(idempotency_key or "").strip()
    reference = str(return_reference or "").strip() or None
    if not reason or len(reason) > 255:
        raise InventoryOperationError("A supplier-return reason of 1–255 characters is required.")
    if not key or len(key) > 80:
        raise InventoryOperationError("A supplier-return idempotency key of 1–80 characters is required.")
    if reference and len(reference) > 80:
        raise InventoryOperationError("Supplier return reference must be at most 80 characters.")

    existing = db.session.scalar(
        select(SupplierReturn).where(SupplierReturn.idempotency_key == key)
    )
    if existing is not None:
        if (
            existing.inventory_batch_id != batch_id
            or existing.processed_by_id != processed_by_id
            or existing.quantity != amount
            or existing.reason != reason
            or existing.return_reference != reference
        ):
            raise IdempotencyConflict("Supplier-return idempotency key was reused for a different request.")
        return existing

    batch = db.session.execute(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .with_for_update()
    ).scalar_one_or_none()
    if batch is None:
        raise InventoryOperationError("Inventory batch does not exist.")
    existing = db.session.scalar(
        select(SupplierReturn).where(SupplierReturn.idempotency_key == key)
    )
    if existing is not None:
        if (
            existing.inventory_batch_id != batch_id
            or existing.processed_by_id != processed_by_id
            or existing.quantity != amount
            or existing.reason != reason
            or existing.return_reference != reference
        ):
            raise IdempotencyConflict("Supplier-return idempotency key was reused for a different request.")
        return existing
    supplier_id = batch.receipt_line.goods_receipt.purchase_order.supplier_id
    if batch.quantity_remaining < amount:
        raise InventoryOperationError("Supplier-return quantity exceeds the batch's remaining stock.")

    supplier_return = SupplierReturn(
        inventory_batch_id=batch.id,
        supplier_id=supplier_id,
        quantity=amount,
        return_reference=reference,
        reason=reason,
        idempotency_key=key,
        processed_by_id=processed_by_id,
    )
    db.session.add(supplier_return)
    db.session.flush()

    batch.quantity_remaining -= amount
    if batch.quantity_remaining == 0:
        batch.status = "depleted"

    movement = InventoryMovement(
        inventory_batch_id=batch.id,
        movement_type="supplier_return",
        quantity_delta=-amount,
        quantity_after=batch.quantity_remaining,
        reference_type="supplier_return",
        reference_id=supplier_return.id,
        idempotency_key=f"{key}:movement",
        reason=reason,
        created_by_id=processed_by_id,
    )
    db.session.add(movement)
    db.session.flush()

    record_audit_event(
        actor_id=processed_by_id,
        action="procurement.supplier_return.posted",
        entity_type="supplier_return",
        entity_id=supplier_return.id,
        reason=reason,
        details={
            "batch_id": batch.id,
            "supplier_id": supplier_id,
            "quantity": str(amount),
            "quantity_after": str(batch.quantity_remaining),
            "return_reference": reference,
        },
    )
    db.session.flush()
    return supplier_return
