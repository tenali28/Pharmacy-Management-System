"""Goods receipt posting and partial purchase-order receiving.

A receipt header, receipt lines, inventory batches, stock movements, purchase-order
status and audit event are committed by the caller as one transaction.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import (
    GoodsReceipt, GoodsReceiptLine, InventoryBatch, PurchaseOrder,
    PurchaseOrderLine,
)
from .audit import record_audit_event
from .inventory import InventoryOperationError, receive_goods_receipt_line


class GoodsReceivingError(ValueError):
    """A goods receipt violates a receiving or inventory business rule."""


def _required_text(value, field, limit):
    if not isinstance(value, str) or not value.strip():
        raise GoodsReceivingError(f"{field} is required.")
    result = value.strip()
    if len(result) > limit:
        raise GoodsReceivingError(f"{field} must be at most {limit} characters.")
    return result


def _decimal(value, field, scale, *, minimum=Decimal("0")):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise GoodsReceivingError(f"{field} must be a valid number.") from None
    quantum = Decimal(1).scaleb(-scale)
    if not result.is_finite() or result < minimum or result != result.quantize(quantum):
        raise GoodsReceivingError(
            f"{field} must be at least {minimum} and support at most {scale} decimal places."
        )
    return result


def _received_quantity(order_line_id):
    value = db.session.scalar(
        select(func.coalesce(func.sum(GoodsReceiptLine.quantity_received), 0))
        .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id)
        .where(GoodsReceiptLine.purchase_order_line_id == order_line_id)
    )
    return Decimal(value)


def post_goods_receipt(
    *, purchase_order_id, receipt_number, supplier_invoice_number,
    received_by_id, lines, notes=None,
):
    """Post one or more received batches against an open submitted PO.

    Each item must contain purchase_order_line_id, batch_number,
    manufacture_date (date or None), expiry_date (date), quantity_received,
    unit_cost and selling_price. Partial receipts are allowed; over-receipts
    and duplicate batch identities are rejected.
    """
    number = _required_text(receipt_number, "Receipt number", 40)
    invoice = (supplier_invoice_number or "").strip() or None
    if invoice and len(invoice) > 80:
        raise GoodsReceivingError("Supplier invoice number must be at most 80 characters.")
    if not isinstance(lines, (list, tuple)) or not lines:
        raise GoodsReceivingError("Add at least one received batch line.")

    order = db.session.execute(
        select(PurchaseOrder)
        .where(PurchaseOrder.id == purchase_order_id)
        .options(selectinload(PurchaseOrder.lines))
        .with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise GoodsReceivingError("Purchase order was not found.")
    if order.status not in {"submitted", "partially_received"}:
        raise GoodsReceivingError("Only submitted or partially received orders can be received.")

    order_lines = {line.id: line for line in order.lines}
    normalized = []
    seen_lines = set()
    for index, item in enumerate(lines, start=1):
        try:
            line_id = int(item.get("purchase_order_line_id"))
        except (AttributeError, TypeError, ValueError):
            raise GoodsReceivingError(f"Receipt line {index}: select a valid purchase-order line.") from None
        if line_id in seen_lines:
            raise GoodsReceivingError("A purchase-order line can appear only once in a receipt.")
        seen_lines.add(line_id)
        order_line = order_lines.get(line_id)
        if order_line is None:
            raise GoodsReceivingError(f"Receipt line {index}: line does not belong to this purchase order.")

        quantity = _decimal(item.get("quantity_received"), f"Line {index} received quantity", 3, minimum=Decimal("0.001"))
        already_received = _received_quantity(line_id)
        remaining = order_line.quantity_ordered - already_received
        if quantity > remaining:
            raise GoodsReceivingError(
                f"Line {index}: received quantity exceeds the outstanding quantity ({remaining})."
            )
        batch_number = _required_text(item.get("batch_number"), f"Line {index} batch number", 80)
        expiry = item.get("expiry_date")
        manufacture = item.get("manufacture_date")
        if not isinstance(expiry, date) or isinstance(expiry, type(None)):
            raise GoodsReceivingError(f"Line {index}: a valid expiry date is required.")
        if manufacture is not None and not isinstance(manufacture, date):
            raise GoodsReceivingError(f"Line {index}: manufacture date is invalid.")
        if manufacture and manufacture > expiry:
            raise GoodsReceivingError(f"Line {index}: manufacture date cannot be after expiry date.")
        if expiry < date.today():
            raise GoodsReceivingError(f"Line {index}: expired stock cannot be received.")
        cost = _decimal(item.get("unit_cost"), f"Line {index} unit cost", 4)
        price = _decimal(item.get("selling_price"), f"Line {index} selling price", 4)
        duplicate = db.session.scalar(
            select(InventoryBatch.id).where(
                InventoryBatch.medicine_id == order_line.medicine_id,
                InventoryBatch.batch_number == batch_number,
            )
        )
        if duplicate is not None:
            raise GoodsReceivingError(
                f"Line {index}: batch number already exists for this medicine."
            )
        normalized.append((order_line, batch_number, manufacture, expiry, quantity, cost, price))

    receipt = GoodsReceipt(
        receipt_number=number,
        purchase_order_id=order.id,
        supplier_invoice_number=invoice,
        received_by_id=received_by_id,
        notes=(notes or "").strip() or None,
    )
    db.session.add(receipt)
    db.session.flush()

    for line_number, (order_line, batch_number, manufacture, expiry, quantity, cost, price) in enumerate(normalized, start=1):
        receipt_line = GoodsReceiptLine(
            goods_receipt_id=receipt.id,
            purchase_order_line_id=order_line.id,
            line_number=line_number,
            batch_number=batch_number,
            manufacture_date=manufacture,
            expiry_date=expiry,
            quantity_received=quantity,
            unit_cost=cost,
        )
        db.session.add(receipt_line)
        db.session.flush()
        try:
            receive_goods_receipt_line(
                receipt_line_id=receipt_line.id,
                created_by_id=received_by_id,
                selling_price=price,
                idempotency_key=f"goods-receipt:{number}:{line_number}",
            )
        except InventoryOperationError as exc:
            raise GoodsReceivingError(str(exc)) from exc

    all_received = True
    for order_line in order.lines:
        if _received_quantity(order_line.id) < order_line.quantity_ordered:
            all_received = False
            break
    order.status = "received" if all_received else "partially_received"
    db.session.flush()
    record_audit_event(
        actor_id=received_by_id,
        action="procurement.goods_receipt.posted",
        entity_type="goods_receipt",
        entity_id=receipt.id,
        details={
            "receipt_number": receipt.receipt_number,
            "purchase_order_id": order.id,
            "line_count": len(normalized),
            "status_after": order.status,
        },
    )
    return receipt
