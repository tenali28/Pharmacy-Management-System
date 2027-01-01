"""Transactional inventory operations.

Callers own the surrounding transaction and must commit or roll back. Every
successful stock balance change appends a corresponding movement in the same
database transaction. These functions deliberately never commit on the caller's behalf.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from ..extensions import db
from ..models import (
    GoodsReceiptLine,
    InventoryBatch,
    InventoryInspection,
    InventoryMovement,
    InventoryRecall,
)
from .audit import record_audit_event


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
    normalized = quantity.quantize(Decimal("0.001"))
    if normalized != quantity:
        raise InventoryOperationError("Quantity supports at most three decimal places.")
    return normalized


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

    if delta > 0:
        prior_recall_id = db.session.scalar(
            select(InventoryRecall.id)
            .where(InventoryRecall.inventory_batch_id == batch.id)
            .limit(1)
        )
        if prior_recall_id is not None:
            raise InventoryOperationError(
                "Stock from a recalled batch cannot be restored through an adjustment."
            )

        latest_inspection = db.session.scalar(
            select(InventoryInspection)
            .where(InventoryInspection.inventory_batch_id == batch.id)
            .order_by(
                InventoryInspection.created_at.desc(),
                InventoryInspection.id.desc(),
            )
            .limit(1)
        )
        if (
            latest_inspection is not None
            and latest_inspection.decision in {"quarantined", "written_off"}
        ):
            raise InventoryOperationError(
                "Stock from a quarantined or written-off batch cannot be restored "
                "through an adjustment. An explicit inspection release is required."
            )

    if batch.status in {"recalled", "quarantined", "expired"} and delta < 0:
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


def consume_fefo_stock(
    *, medicine_id, quantity, sale_line_id, created_by_id, idempotency_key
):
    """Consume eligible stock in FEFO order and append one movement per batch.

    Must run inside the caller's sale transaction. InnoDB row locks protect the
    selected balances against concurrent sales; a shortage raises before any
    caller commits, so the whole sale transaction must be rolled back.
    """
    requested = _quantity(quantity)
    if requested <= 0:
        raise InventoryOperationError("Sale quantity must be greater than zero.")
    if not idempotency_key or len(idempotency_key) > 70:
        raise InventoryOperationError("A non-empty idempotency key of at most 70 characters is required.")

    existing = db.session.scalars(
        select(InventoryMovement).where(
            InventoryMovement.reference_type == "sale_line",
            InventoryMovement.reference_id == sale_line_id,
            InventoryMovement.movement_type == "sale",
        )
    ).all()
    if existing:
        consumed = sum((-movement.quantity_delta for movement in existing), Decimal("0.000"))
        if consumed != requested or any(
            not movement.idempotency_key.startswith(f"{idempotency_key}:")
            for movement in existing
        ):
            raise IdempotencyConflict("Sale line already consumed stock with a different request.")
        return existing

    today = date.today()
    batches = db.session.execute(
        select(InventoryBatch)
        .where(
            InventoryBatch.medicine_id == medicine_id,
            InventoryBatch.status == "available",
            InventoryBatch.quantity_remaining > 0,
            InventoryBatch.expiry_date >= today,
        )
        .order_by(InventoryBatch.expiry_date.asc(), InventoryBatch.received_at.asc(), InventoryBatch.id.asc())
        .with_for_update()
    ).scalars().all()

    available = sum((batch.quantity_remaining for batch in batches), Decimal("0.000"))
    if available < requested:
        raise InventoryOperationError("Insufficient eligible, unexpired stock for this sale.")

    remaining = requested
    movements = []
    for batch in batches:
        if remaining <= 0:
            break
        take = min(batch.quantity_remaining, remaining)
        batch.quantity_remaining -= take
        if batch.quantity_remaining == 0:
            batch.status = "depleted"
        movement = InventoryMovement(
            inventory_batch_id=batch.id,
            movement_type="sale",
            quantity_delta=-take,
            quantity_after=batch.quantity_remaining,
            reference_type="sale_line",
            reference_id=sale_line_id,
            idempotency_key=f"{idempotency_key}:{batch.id}",
            created_by_id=created_by_id,
            reason="FEFO sale allocation",
        )
        db.session.add(movement)
        movements.append(movement)
        remaining -= take

    db.session.flush()
    return movements


def quarantine_inventory_batch(
    *, batch_id, quarantined_by_id, reason, idempotency_key
):
    """Move an available batch into quarantine and record the decision atomically."""
    reason = str(reason or "").strip()
    key = str(idempotency_key or "").strip()
    if not reason or len(reason) > 255:
        raise InventoryOperationError("A quarantine reason of 1–255 characters is required.")
    if not key or len(key) > 80:
        raise InventoryOperationError("A quarantine idempotency key of 1–80 characters is required.")

    existing = db.session.scalar(
        select(InventoryInspection).where(InventoryInspection.idempotency_key == key)
    )
    if existing is not None:
        if (
            existing.inventory_batch_id != batch_id
            or existing.inspected_by_id != quarantined_by_id
            or existing.decision != "quarantined"
            or existing.reason != reason
        ):
            raise IdempotencyConflict("Quarantine idempotency key was reused for a different request.")
        return existing

    batch = db.session.execute(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .with_for_update()
    ).scalar_one_or_none()
    if batch is None:
        raise InventoryOperationError("Inventory batch does not exist.")
    if batch.status != "available":
        raise InventoryOperationError("Only available batches can be moved into quarantine.")
    if batch.quantity_remaining <= 0:
        raise InventoryOperationError("A batch with no remaining stock cannot be quarantined.")
    if batch.expiry_date < date.today():
        raise InventoryOperationError("Expired batches cannot be moved into quarantine.")

    event = InventoryInspection(
        inventory_batch_id=batch.id,
        decision="quarantined",
        reason=reason,
        idempotency_key=key,
        inspected_by_id=quarantined_by_id,
    )
    batch.status = "quarantined"
    db.session.add(event)
    db.session.flush()
    record_audit_event(
        actor_id=quarantined_by_id,
        action="inventory.quarantine.created",
        entity_type="inventory_batch",
        entity_id=batch.id,
        reason=reason,
        details={"inspection_id": event.id, "quantity_remaining": str(batch.quantity_remaining)},
    )
    db.session.flush()
    return event


def inspect_quarantined_batch(
    *, batch_id, inspected_by_id, decision, reason, idempotency_key
):
    """Record a quarantine decision and release or write off the batch.

    The caller owns the transaction and must commit or roll back.
    """
    decision = str(decision or "").strip().lower()
    reason = str(reason or "").strip()
    key = str(idempotency_key or "").strip()
    if decision not in {"release", "write_off"}:
        raise InventoryOperationError("Inspection decision must be release or write_off.")
    if not reason or len(reason) > 255:
        raise InventoryOperationError("A reason of 1–255 characters is required.")
    if not key or len(key) > 80:
        raise InventoryOperationError("An idempotency key of 1–80 characters is required.")

    existing = db.session.scalar(
        select(InventoryInspection).where(InventoryInspection.idempotency_key == key)
    )
    if existing is not None:
        expected_decision = "released" if decision == "release" else "written_off"
        if (
            existing.inventory_batch_id != batch_id
            or existing.inspected_by_id != inspected_by_id
            or existing.decision != expected_decision
            or existing.reason != reason
        ):
            raise IdempotencyConflict(
                "Inspection idempotency key was reused for a different request."
            )
        return existing

    batch = db.session.execute(
        select(InventoryBatch)
        .where(InventoryBatch.id == batch_id)
        .with_for_update()
    ).scalar_one_or_none()
    if batch is None:
        raise InventoryOperationError("Inventory batch does not exist.")
    if batch.status != "quarantined":
        raise InventoryOperationError("Only quarantined batches can be inspected.")
    if batch.quantity_remaining <= 0:
        raise InventoryOperationError("A batch with no remaining stock cannot be inspected.")
    if decision == "release" and batch.expiry_date < date.today():
        raise InventoryOperationError("Expired stock cannot be released from quarantine.")

    inspection = InventoryInspection(
        inventory_batch_id=batch.id,
        decision="released" if decision == "release" else "written_off",
        reason=reason,
        idempotency_key=key,
        inspected_by_id=inspected_by_id,
    )
    db.session.add(inspection)
    db.session.flush()

    if decision == "release":
        batch.status = "available"
    else:
        quantity_to_write_off = batch.quantity_remaining
        adjust_batch_quantity(
            batch_id=batch.id,
            quantity_delta=-quantity_to_write_off,
            created_by_id=inspected_by_id,
            reason=f"Quarantine inspection write-off: {reason}"[:255],
            idempotency_key=f"{key}:writeoff",
            movement_type="write_off",
        )

    record_audit_event(
        actor_id=inspected_by_id,
        action=f"inventory.quarantine.{inspection.decision}",
        entity_type="inventory_batch",
        entity_id=batch.id,
        reason=reason,
        details={
            "inspection_id": inspection.id,
            "decision": inspection.decision,
            "quantity_remaining": str(batch.quantity_remaining),
        },
    )
    db.session.flush()
    return inspection