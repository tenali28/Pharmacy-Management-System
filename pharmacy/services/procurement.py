"""Validated purchase-order operations.

All functions participate in the caller's transaction. They flush for generated
IDs and constraint feedback, but never commit.
"""

from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from ..extensions import db
from ..models import Medicine, PurchaseOrder, PurchaseOrderLine, Supplier
from .audit import record_audit_event


class ProcurementOperationError(ValueError):
    """A procurement request violates a business rule."""


def _text(value, field, limit):
    if not isinstance(value, str) or not value.strip():
        raise ProcurementOperationError(f"{field} is required.")
    value = value.strip()
    if len(value) > limit:
        raise ProcurementOperationError(f"{field} must be at most {limit} characters.")
    return value


def _decimal(value, field, scale, *, minimum=Decimal("0")):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ProcurementOperationError(f"{field} must be a valid number.") from None
    quantum = Decimal(1).scaleb(-scale)
    if not number.is_finite() or number < minimum or number != number.quantize(quantum):
        raise ProcurementOperationError(
            f"{field} must be at least {minimum} and support at most {scale} decimal places."
        )
    return number


def create_purchase_order(*, order_number, supplier_id, lines, created_by_id,
                          expected_at=None, notes=None):
    """Create a draft order with validated, unique active medicine lines."""
    number = _text(order_number, "Order number", 40)
    supplier = db.session.execute(
        select(Supplier).where(Supplier.id == supplier_id).with_for_update()
    ).scalar_one_or_none()
    if supplier is None or not supplier.is_active:
        raise ProcurementOperationError("Select an active supplier.")

    if not isinstance(lines, (list, tuple)) or not lines:
        raise ProcurementOperationError("Add at least one medicine line.")

    normalized = []
    seen = set()
    for index, item in enumerate(lines, start=1):
        if not isinstance(item, dict):
            raise ProcurementOperationError("Each purchase-order line must be valid.")
        medicine_id = item.get("medicine_id")
        if medicine_id in seen:
            raise ProcurementOperationError("A medicine can appear only once per order.")
        seen.add(medicine_id)
        medicine = db.session.get(Medicine, medicine_id)
        if medicine is None or not medicine.is_active:
            raise ProcurementOperationError(f"Line {index}: select an active medicine.")
        quantity = _decimal(item.get("quantity"), f"Line {index} quantity", 3, minimum=Decimal("0.001"))
        cost = _decimal(item.get("unit_cost"), f"Line {index} unit cost", 4)
        normalized.append((medicine, quantity, cost))

    order = PurchaseOrder(
        order_number=number,
        supplier=supplier,
        status="draft",
        created_by_id=created_by_id,
        expected_at=expected_at,
        notes=(notes or "").strip() or None,
    )
    db.session.add(order)
    db.session.flush()

    for line_number, (medicine, quantity, cost) in enumerate(normalized, start=1):
        db.session.add(PurchaseOrderLine(
            purchase_order_id=order.id,
            line_number=line_number,
            medicine_id=medicine.id,
            quantity_ordered=quantity,
            unit_cost=cost,
        ))
    db.session.flush()
    record_audit_event(
        actor_id=created_by_id,
        action="procurement.purchase_order.created",
        entity_type="purchase_order",
        entity_id=order.id,
        details={"order_number": order.order_number, "line_count": len(normalized)},
    )
    return order


def submit_purchase_order(*, purchase_order_id, actor_id):
    """Transition a complete draft order to submitted; no post-submit edits."""
    order = db.session.execute(
        select(PurchaseOrder)
        .where(PurchaseOrder.id == purchase_order_id)
        .with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise ProcurementOperationError("Purchase order was not found.")
    if order.status != "draft":
        raise ProcurementOperationError("Only draft purchase orders can be submitted.")
    if not order.lines:
        raise ProcurementOperationError("A purchase order must contain at least one line.")
    order.status = "submitted"
    db.session.flush()
    record_audit_event(
        actor_id=actor_id,
        action="procurement.purchase_order.submitted",
        entity_type="purchase_order",
        entity_id=order.id,
    )
    return order
