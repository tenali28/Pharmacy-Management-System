"""Traceable customer returns, refunds, and full sale voids.

All functions are transaction-aware and deliberately leave commit/rollback to
the caller. Refunds are recorded against original captured payments; stock is
returned to its original batch and is only sellable after explicit acceptance.
"""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select

from ..extensions import db
from ..models import (
    CustomerReturn, CustomerReturnLine, InventoryBatch, InventoryMovement,
    Payment, Refund, Sale, SaleLineAllocation,
)
from .inventory import IdempotencyConflict, InventoryOperationError
from .audit import record_audit_event


CENT = Decimal("0.01")


class ReturnOperationError(ValueError):
    """A return or refund violates a business rule."""


def _get_reversible_sale_movement(*, batch_id, sale_line_id, quantity):
    """Lock and validate the original sale movement before restoring stock."""
    original = db.session.execute(
        select(InventoryMovement)
        .where(
            InventoryMovement.inventory_batch_id == batch_id,
            InventoryMovement.movement_type == "sale",
            InventoryMovement.reference_type == "sale_line",
            InventoryMovement.reference_id == sale_line_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if original is None or original.quantity_delta >= 0:
        raise ReturnOperationError(
            "The original negative sale inventory movement could not be located."
        )

    already_reversed = db.session.scalar(
        select(db.func.coalesce(db.func.sum(InventoryMovement.quantity_delta), 0))
        .where(InventoryMovement.reverses_movement_id == original.id)
    )
    remaining_reversible = -original.quantity_delta - Decimal(str(already_reversed or 0))
    if quantity > remaining_reversible:
        raise ReturnOperationError(
            "Return or void quantity exceeds the original movement's remaining reversible quantity."
        )
    return original


def _money(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ReturnOperationError("Refund amount must be finite and non-negative.")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _refund_payments(customer_return, payments, amount, actor_id, key):
    remaining = amount
    for payment in payments:
        already_refunded = db.session.scalar(
            select(db.func.coalesce(db.func.sum(Refund.amount), 0)).where(
                Refund.payment_id == payment.id,
                Refund.status.in_({"pending", "processed"}),
            )
        )
        available = payment.amount - Decimal(str(already_refunded or 0))
        take = min(available, remaining)
        if take <= 0:
            continue
        db.session.add(Refund(
            customer_return_id=customer_return.id,
            payment_id=payment.id,
            idempotency_key=f"{key}:payment:{payment.id}",
            amount=take,
            status="pending",
            processed_by_id=actor_id,
        ))
        remaining -= take
        payment.status = "refund_pending"
        if remaining == 0:
            break
    if remaining != 0:
        raise ReturnOperationError("Refund exceeds the remaining captured payment balance.")


def process_customer_return(
    *,
    sale_id,
    processed_by_id,
    return_number,
    idempotency_key,
    items,
    reason,
    restock_resalable=False,
):
    """Return quantities by sale-allocation ID and refund their snapshot value.

    items: [{"allocation_id": int, "quantity": decimal}]
    A returned item always increases physical batch stock. If it is not
    explicitly marked resalable, the batch is quarantined and excluded from
    FEFO sales until a separate inspection/release workflow is implemented.
    """
    key = str(idempotency_key or "").strip()
    number = str(return_number or "").strip()
    reason = str(reason or "").strip()
    if not key or len(key) > 100 or not number or len(number) > 40:
        raise ReturnOperationError("Return number and idempotency key are required.")
    if not reason:
        raise ReturnOperationError("A return reason is required.")
    if not isinstance(items, (list, tuple)) or not items:
        raise ReturnOperationError("At least one return line is required.")

    requested = {}
    for item in items:
        try:
            allocation_id = int(item["allocation_id"])
            quantity = Decimal(str(item["quantity"]))
        except (KeyError, TypeError, ValueError):
            raise ReturnOperationError("Each return line needs an allocation ID and quantity.") from None
        if allocation_id <= 0 or not quantity.is_finite() or quantity <= 0:
            raise ReturnOperationError("Return quantities and allocation IDs must be positive.")
        if quantity.quantize(Decimal("0.001")) != quantity:
            raise ReturnOperationError("Return quantity supports at most three decimal places.")
        if allocation_id in requested:
            raise ReturnOperationError("Duplicate allocation IDs are not allowed.")
        requested[allocation_id] = quantity

    existing = db.session.scalar(
        select(CustomerReturn).where(CustomerReturn.idempotency_key == key)
    )
    if existing:
        stored = {
            line.sale_line_allocation_id: Decimal(str(line.quantity))
            for line in existing.lines
        }
        if (
            existing.sale_id != sale_id
            or existing.return_number != number
            or existing.reason != reason
            or existing.status != "posted"
            or stored != requested
            or any(line.restocked != bool(restock_resalable) for line in existing.lines)
        ):
            raise IdempotencyConflict("Return idempotency key was reused for a different request.")
        return existing

    sale = db.session.execute(
        select(Sale).where(Sale.id == sale_id).with_for_update()
    ).scalar_one_or_none()
    if sale is None or sale.status != "posted":
        raise ReturnOperationError("Only a posted sale can be returned.")

    payments = db.session.scalars(
        select(Payment).where(Payment.sale_id == sale.id).order_by(Payment.id).with_for_update()
    ).all()
    allocation_rows = db.session.scalars(
        select(SaleLineAllocation)
        .where(SaleLineAllocation.id.in_(list(requested)))
        .order_by(SaleLineAllocation.id)
        .with_for_update()
    ).all()
    if len(allocation_rows) != len(requested):
        raise ReturnOperationError("One or more sale allocations do not exist.")

    refund_total = Decimal("0.00")
    line_data = []
    for allocation in allocation_rows:
        if allocation.sale_line.sale_id != sale.id:
            raise ReturnOperationError("An allocation does not belong to this sale.")
        already = db.session.scalar(
            select(db.func.coalesce(db.func.sum(CustomerReturnLine.quantity), 0))
            .join(CustomerReturn, CustomerReturnLine.customer_return_id == CustomerReturn.id)
            .where(
                CustomerReturnLine.sale_line_allocation_id == allocation.id,
                CustomerReturn.status == "posted",
            )
        )
        available = allocation.quantity - Decimal(str(already or 0))
        quantity = requested[allocation.id]
        if quantity > available:
            raise ReturnOperationError("Return quantity exceeds the unreturned sold quantity.")
        # Prorate sale-level discount and tax across gross line value. Use a
        # cumulative target per allocation so repeated partial returns cannot
        # gain or lose cents through independent rounding.
        if sale.subtotal <= 0:
            raise ReturnOperationError("Sale subtotal must be positive to calculate a return.")
        ratio = Decimal(str(sale.total_amount)) / Decimal(str(sale.subtotal))
        previously_refunded = db.session.scalar(
            select(db.func.coalesce(db.func.sum(CustomerReturnLine.refund_amount), 0))
            .join(CustomerReturn, CustomerReturnLine.customer_return_id == CustomerReturn.id)
            .where(
                CustomerReturnLine.sale_line_allocation_id == allocation.id,
                CustomerReturn.status == "posted",
            )
        )
        previously_returned = Decimal(str(already or 0))
        cumulative_gross = (previously_returned + quantity) * allocation.unit_price
        cumulative_refund = (cumulative_gross * ratio).quantize(CENT, rounding=ROUND_HALF_UP)
        refund = cumulative_refund - Decimal(str(previously_refunded or 0))
        refund = _money(refund)
        refund_total += refund
        line_data.append((allocation, quantity, refund))

    refund_total = _money(refund_total)
    if refund_total <= 0:
        raise ReturnOperationError("A zero-value return cannot create a refund.")

    customer_return = CustomerReturn(
        return_number=number,
        idempotency_key=key,
        sale_id=sale.id,
        processed_by_id=processed_by_id,
        status="posted",
        reason=reason,
        refund_total=refund_total,
    )
    db.session.add(customer_return)
    db.session.flush()

    for allocation, quantity, refund in line_data:
        batch = db.session.execute(
            select(InventoryBatch)
            .where(InventoryBatch.id == allocation.inventory_batch_id)
            .with_for_update()
        ).scalar_one()
        can_restock = (
            bool(restock_resalable)
            and batch.expiry_date >= date.today()
            and batch.status not in {"recalled", "quarantined", "expired"}
        )
        restored_balance = batch.quantity_remaining + quantity
        if restored_balance > batch.quantity_received:
            raise ReturnOperationError(
                "Return would increase batch stock above its received quantity."
            )
        batch.quantity_remaining = restored_balance
        if can_restock:
            batch.status = "available"
        elif batch.status not in {"recalled", "expired"}:
            batch.status = "quarantined"

        return_line = CustomerReturnLine(
            customer_return_id=customer_return.id,
            sale_line_allocation_id=allocation.id,
            inventory_batch_id=batch.id,
            quantity=quantity,
            refund_amount=refund,
            restocked=can_restock,
        )
        db.session.add(return_line)
        db.session.flush()
        original_sale_movement = _get_reversible_sale_movement(
            batch_id=batch.id,
            sale_line_id=allocation.sale_line_id,
            quantity=quantity,
        )

        db.session.add(InventoryMovement(
            inventory_batch_id=batch.id,
            reverses_movement_id=original_sale_movement.id,
            movement_type="customer_return",
            quantity_delta=quantity,
            quantity_after=batch.quantity_remaining,
            reference_type="customer_return_line",
            reference_id=return_line.id,
            idempotency_key=f"{key}:allocation:{allocation.id}",
            reason=reason,
            created_by_id=processed_by_id,
        ))

    _refund_payments(customer_return, payments, refund_total, processed_by_id, key)
    record_audit_event(
        actor_id=processed_by_id,
        action="customer_return.posted",
        entity_type="customer_return",
        entity_id=customer_return.id,
        reason=reason,
        details={"sale_id": sale.id, "refund_total": str(refund_total), "line_count": len(line_data)},
    )
    db.session.flush()
    return customer_return


def void_sale(*, sale_id, actor_id, reason, idempotency_key):
    """Void a posted sale only when no customer return has been posted.

    Restores every sale allocation to its original batch, records reversal
    movements, and fully refunds captured payments in the same transaction.
    """
    reason = str(reason or "").strip()
    key = str(idempotency_key or "").strip()
    if not reason or not key or len(key) > 100:
        raise ReturnOperationError("A reason and idempotency key are required.")

    existing = db.session.scalar(
        select(CustomerReturn).where(CustomerReturn.idempotency_key == key)
    )
    if existing:
        if existing.sale_id == sale_id and existing.reason == f"Sale void: {reason}"[:255]:
            return existing
        raise IdempotencyConflict("This idempotency key has already been used by another return.")

    sale = db.session.execute(
        select(Sale).where(Sale.id == sale_id).with_for_update()
    ).scalar_one_or_none()
    if sale is None or sale.status != "posted":
        raise ReturnOperationError("Only a posted sale can be voided.")
    prior_returns = db.session.scalar(
        select(CustomerReturn.id).where(
            CustomerReturn.sale_id == sale.id,
            CustomerReturn.status == "posted",
        ).limit(1)
    )
    if prior_returns:
        raise ReturnOperationError("A sale with posted customer returns cannot be voided.")

    payments = db.session.scalars(
        select(Payment).where(Payment.sale_id == sale.id).order_by(Payment.id).with_for_update()
    ).all()
    if not payments:
        raise ReturnOperationError("Sale has no payment records to refund.")

    allocations = db.session.scalars(
        select(SaleLineAllocation)
        .join(SaleLineAllocation.sale_line)
        .where(SaleLineAllocation.sale_line.has(sale_id=sale.id))
        .order_by(SaleLineAllocation.id)
        .with_for_update()
    ).all()
    for allocation in allocations:
        batch = db.session.execute(
            select(InventoryBatch).where(
                InventoryBatch.id == allocation.inventory_batch_id
            ).with_for_update()
        ).scalar_one()
        restored_balance = batch.quantity_remaining + allocation.quantity
        if restored_balance > batch.quantity_received:
            raise ReturnOperationError(
                "Sale void would increase batch stock above its received quantity."
            )
        batch.quantity_remaining = restored_balance
        if batch.expiry_date >= date.today() and batch.status not in {"recalled", "quarantined"}:
            batch.status = "available"
        else:
            batch.status = "expired" if batch.expiry_date < date.today() else batch.status
        original_sale_movement = _get_reversible_sale_movement(
            batch_id=batch.id,
            sale_line_id=allocation.sale_line_id,
            quantity=allocation.quantity,
        )

        db.session.add(InventoryMovement(
            inventory_batch_id=batch.id,
            reverses_movement_id=original_sale_movement.id,
            movement_type="reversal",
            quantity_delta=allocation.quantity,
            quantity_after=batch.quantity_remaining,
            reference_type="sale_void",
            reference_id=sale.id,
            idempotency_key=f"{key}:allocation:{allocation.id}",
            reason=reason,
            created_by_id=actor_id,
        ))

    void_return = CustomerReturn(
        return_number=f"VOID-{sale.sale_number}"[:40],
        idempotency_key=key,
        sale_id=sale.id,
        processed_by_id=actor_id,
        status="posted",
        reason=f"Sale void: {reason}"[:255],
        refund_total=sale.total_amount,
    )
    db.session.add(void_return)
    db.session.flush()
    for payment in payments:
        already = db.session.scalar(
            select(db.func.coalesce(db.func.sum(Refund.amount), 0)).where(
                Refund.payment_id == payment.id,
                Refund.status.in_({"pending", "processed"}),
            )
        )
        amount = payment.amount - Decimal(str(already or 0))
        if amount > 0:
            db.session.add(Refund(
                customer_return_id=void_return.id,
                payment_id=payment.id,
                idempotency_key=f"{key}:payment:{payment.id}",
                amount=amount,
                status="pending",
                processed_by_id=actor_id,
            ))
        if amount > 0:
            payment.status = "refund_pending"
    sale.status = "voided"
    record_audit_event(
        actor_id=actor_id,
        action="sale.voided",
        entity_type="sale",
        entity_id=sale.id,
        reason=reason,
        details={"refund_total": str(sale.total_amount), "allocation_count": len(allocations)},
    )
    db.session.flush()
    return void_return



def complete_refund(*, refund_id, actor_id, succeeded, gateway_reference=None, failure_reason=None):
    """Record the gateway/operator outcome for a previously requested refund."""
    refund = db.session.execute(
        select(Refund).where(Refund.id == refund_id).with_for_update()
    ).scalar_one_or_none()
    if refund is None:
        raise ReturnOperationError("Refund record does not exist.")
    if refund.status != "pending":
        raise ReturnOperationError("Only a pending refund can be completed.")

    refund.processed_by_id = actor_id
    if succeeded:
        refund.status = "processed"
        refund.gateway_reference = str(gateway_reference).strip() if gateway_reference else None
        refund.failure_reason = None
        refund.processed_at = datetime.now(timezone.utc)
    else:
        refund.status = "failed"
        refund.failure_reason = str(failure_reason or "Refund processing failed.")[:255]
        refund.processed_at = datetime.now(timezone.utc)

    payment = db.session.execute(
        select(Payment).where(Payment.id == refund.payment_id).with_for_update()
    ).scalar_one()
    completed = db.session.scalar(
        select(db.func.coalesce(db.func.sum(Refund.amount), 0)).where(
            Refund.payment_id == payment.id,
            Refund.status == "processed",
        )
    )
    pending = db.session.scalar(
        select(db.func.coalesce(db.func.sum(Refund.amount), 0)).where(
            Refund.payment_id == payment.id,
            Refund.status == "pending",
        )
    )
    completed = Decimal(str(completed or 0))
    pending = Decimal(str(pending or 0))
    if completed >= payment.amount:
        payment.status = "refunded"
    elif pending > 0:
        payment.status = "refund_pending" if completed == 0 else "partially_refunded"
    elif completed > 0:
        payment.status = "partially_refunded"
    elif payment.status == "refund_pending":
        payment.status = "captured"

    record_audit_event(
        actor_id=actor_id,
        action="refund.processed" if succeeded else "refund.failed",
        entity_type="refund",
        entity_id=refund.id,
        reason=refund.failure_reason,
        details={"amount": str(refund.amount), "payment_id": payment.id},
    )
    db.session.flush()
    return refund
