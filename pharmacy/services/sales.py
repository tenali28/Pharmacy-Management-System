"""Transactional point-of-sale operations.

A sale, its customer association, line snapshots, FEFO stock movements,
allocations, and payments must be committed or rolled back together.
The caller owns the transaction.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import select

from ..extensions import db
from ..models import (
    Customer,
    Medicine,
    Payment,
    Sale,
    SaleLine,
    SaleLineAllocation,
    User,
)
from .inventory import (
    IdempotencyConflict,
    InventoryOperationError,
    consume_fefo_stock,
)


CENT = Decimal("0.01")
ZERO_MONEY = Decimal("0.00")
ALLOWED_PAYMENT_METHODS = {
    "cash", "card", "upi", "bank_transfer", "other",
}


class SaleOperationError(ValueError):
    """A requested sale violates a point-of-sale business rule."""


def _decimal(value, label):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise SaleOperationError(
            f"{label} must be a valid decimal."
        ) from None

    if not result.is_finite():
        raise SaleOperationError(f"{label} must be finite.")

    return result


def _money(value, label, *, allow_zero=True):
    amount = _decimal(value, label)

    if amount < 0 or (not allow_zero and amount == 0):
        qualifier = "non-negative" if allow_zero else "greater than zero"
        raise SaleOperationError(f"{label} must be {qualifier}.")

    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _normalise_customer_id(customer_id):
    """Validate the optional customer identifier's basic representation."""
    if customer_id is None or customer_id == "":
        return None

    try:
        normalised = int(customer_id)
    except (TypeError, ValueError):
        raise SaleOperationError(
            "Select a valid customer."
        ) from None

    if normalised <= 0:
        raise SaleOperationError("Select a valid customer.")

    return normalised


def _normalise_items(items):
    if not isinstance(items, (list, tuple)) or not items:
        raise SaleOperationError("A sale must contain at least one item.")

    normalised = []
    seen = set()

    for item in items:
        if not isinstance(item, dict):
            raise SaleOperationError("Each sale item must be an object.")

        try:
            medicine_id = int(item["medicine_id"])
        except (KeyError, TypeError, ValueError):
            raise SaleOperationError(
                "Each item requires a valid medicine_id."
            ) from None

        if medicine_id <= 0 or medicine_id in seen:
            raise SaleOperationError(
                "Medicine IDs must be positive and unique per sale."
            )

        seen.add(medicine_id)

        quantity = _decimal(item.get("quantity"), "Quantity")

        if quantity <= 0 or quantity.quantize(Decimal("0.001")) != quantity:
            raise SaleOperationError(
                "Quantity must be positive with at most three decimal places."
            )

        normalised.append({
            "medicine_id": medicine_id,
            "quantity": quantity,
        })

    return sorted(normalised, key=lambda item: item["medicine_id"])


def _normalise_payments(payments):
    if not isinstance(payments, (list, tuple)) or not payments:
        raise SaleOperationError("At least one payment is required.")

    result = []

    for payment in payments:
        if not isinstance(payment, dict):
            raise SaleOperationError("Each payment must be an object.")

        method = str(payment.get("payment_method", "")).strip().lower()

        if method not in ALLOWED_PAYMENT_METHODS:
            raise SaleOperationError("Unsupported payment method.")

        amount = _money(
            payment.get("amount"),
            "Payment amount",
            allow_zero=False,
        )

        reference = payment.get("payment_reference")

        if reference is not None:
            reference = str(reference).strip() or None

        result.append({
            "payment_method": method,
            "amount": amount,
            "payment_reference": reference,
        })

    return result


def _same_request(
    existing,
    *,
    sale_number,
    cashier_id,
    customer_id,
    items,
    payments,
    discount,
    tax,
    notes,
):
    if (
        existing.sale_number != sale_number
        or existing.cashier_id != cashier_id
        or existing.customer_id != customer_id
        or existing.discount_amount != discount
        or existing.tax_amount != tax
        or existing.status != "posted"
        or existing.notes != notes
    ):
        return False

    stored_items = sorted(
        (
            {
                "medicine_id": line.medicine_id,
                "quantity": line.quantity,
            }
            for line in existing.lines
        ),
        key=lambda item: item["medicine_id"],
    )

    stored_payments = sorted(
        (
            {
                "payment_method": payment.payment_method,
                "amount": payment.amount,
                "payment_reference": payment.payment_reference,
            }
            for payment in existing.payments
        ),
        key=lambda item: (
            item["payment_method"],
            item["amount"],
            item["payment_reference"] or "",
        ),
    )

    expected_payments = sorted(
        payments,
        key=lambda item: (
            item["payment_method"],
            item["amount"],
            item["payment_reference"] or "",
        ),
    )

    return stored_items == items and stored_payments == expected_payments


def create_sale(
    *,
    sale_number,
    cashier_id,
    items,
    payments,
    idempotency_key,
    customer_id=None,
    discount_amount=ZERO_MONEY,
    tax_amount=ZERO_MONEY,
    notes=None,
):
    """Post a fully paid multi-item sale using FEFO stock allocation.

    Customer association is optional. A new sale may only be associated
    with an active customer.

    The function does not commit. Any exception must cause the caller to roll
    back the surrounding SQLAlchemy transaction.
    """
    sale_number = (
        str(sale_number).strip()
        if sale_number is not None
        else ""
    )
    idempotency_key = (
        str(idempotency_key).strip()
        if idempotency_key is not None
        else ""
    )

    if not sale_number or len(sale_number) > 40:
        raise SaleOperationError(
            "A sale number of 1-40 characters is required."
        )

    if not idempotency_key or len(idempotency_key) > 50:
        raise SaleOperationError(
            "An idempotency key of 1-50 characters is required."
        )

    normalised_customer_id = _normalise_customer_id(customer_id)
    normalised_items = _normalise_items(items)
    normalised_payments = _normalise_payments(payments)

    references = [
        payment["payment_reference"]
        for payment in normalised_payments
        if payment["payment_reference"]
    ]

    if len(references) != len(set(references)):
        raise SaleOperationError(
            "Payment references must be unique within a sale."
        )

    discount = _money(discount_amount, "Discount")
    tax = _money(tax_amount, "Tax")
    normalised_notes = (
        str(notes).strip()[:500] or None
        if notes is not None
        else None
    )

    existing = db.session.scalar(
        select(Sale).where(Sale.idempotency_key == idempotency_key)
    )

    if existing is not None:
        if not _same_request(
            existing,
            sale_number=sale_number,
            cashier_id=cashier_id,
            customer_id=normalised_customer_id,
            items=normalised_items,
            payments=normalised_payments,
            discount=discount,
            tax=tax,
            notes=normalised_notes,
        ):
            raise IdempotencyConflict(
                "This idempotency key belongs to a different sale request."
            )

        return existing

    cashier = db.session.get(User, cashier_id)

    if cashier is None or not cashier.is_active:
        raise SaleOperationError("An active cashier account is required.")

    # Validate a customer only for a new transaction. An exact retry of an
    # already-posted sale remains valid if the customer was later deactivated.
    if normalised_customer_id is not None:
        customer = db.session.scalar(
            select(Customer).where(
                Customer.id == normalised_customer_id,
                Customer.is_active.is_(True),
            )
        )

        if customer is None:
            raise SaleOperationError(
                "The selected customer does not exist or is inactive."
            )

    medicine_ids = [
        item["medicine_id"]
        for item in normalised_items
    ]

    medicines = db.session.scalars(
        select(Medicine)
        .where(
            Medicine.id.in_(medicine_ids),
            Medicine.is_active.is_(True),
        )
        .order_by(Medicine.id)
    ).all()

    medicine_by_id = {
        medicine.id: medicine
        for medicine in medicines
    }

    if len(medicine_by_id) != len(medicine_ids):
        raise SaleOperationError(
            "One or more medicines do not exist or are inactive."
        )

    sale = Sale(
        sale_number=sale_number,
        idempotency_key=idempotency_key,
        status="draft",
        cashier_id=cashier_id,
        customer_id=normalised_customer_id,
        currency_code="INR",
        subtotal=discount,
        discount_amount=discount,
        tax_amount=tax,
        total_amount=tax,
        notes=normalised_notes,
    )

    db.session.add(sale)
    db.session.flush()

    subtotal = ZERO_MONEY

    for line_number, item in enumerate(normalised_items, start=1):
        medicine = medicine_by_id[item["medicine_id"]]

        line = SaleLine(
            sale_id=sale.id,
            line_number=line_number,
            medicine_id=medicine.id,
            medicine_name_snapshot=medicine.name,
            sku_snapshot=medicine.sku,
            quantity=item["quantity"],
            unit_price=ZERO_MONEY,
            unit_cost=ZERO_MONEY,
            line_total=ZERO_MONEY,
        )

        db.session.add(line)
        db.session.flush()

        movements = consume_fefo_stock(
            medicine_id=medicine.id,
            quantity=item["quantity"],
            sale_line_id=line.id,
            created_by_id=cashier_id,
            idempotency_key=f"{idempotency_key}:line:{line.id}",
        )

        line_revenue = ZERO_MONEY
        line_cost = ZERO_MONEY
        allocated_quantity = Decimal("0")

        for movement in movements:
            batch = movement.inventory_batch
            quantity = -movement.quantity_delta

            line_revenue += (
                quantity * batch.selling_price
            ).quantize(
                CENT,
                rounding=ROUND_HALF_UP,
            )

            line_cost += (
                quantity * batch.unit_cost
            ).quantize(
                CENT,
                rounding=ROUND_HALF_UP,
            )

            allocated_quantity += quantity

            db.session.add(
                SaleLineAllocation(
                    sale_line_id=line.id,
                    inventory_batch_id=batch.id,
                    quantity=quantity,
                    unit_cost=batch.unit_cost,
                    unit_price=batch.selling_price,
                )
            )

        if allocated_quantity != item["quantity"]:
            raise SaleOperationError(
                "Stock allocation did not match the requested sale quantity."
            )

        line.line_total = line_revenue
        line.unit_price = (
            line_revenue / item["quantity"]
        ).quantize(
            Decimal("0.0001"),
            rounding=ROUND_HALF_UP,
        )
        line.unit_cost = (
            line_cost / item["quantity"]
        ).quantize(
            Decimal("0.0001"),
            rounding=ROUND_HALF_UP,
        )

        subtotal += line_revenue

    subtotal = subtotal.quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    if discount > subtotal:
        raise SaleOperationError(
            "Discount cannot exceed the sale subtotal."
        )

    total = (
        subtotal - discount + tax
    ).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    if total <= 0:
        raise SaleOperationError(
            "Sale total must be greater than zero."
        )

    payment_total = sum(
        (
            payment["amount"]
            for payment in normalised_payments
        ),
        ZERO_MONEY,
    ).quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )

    if payment_total != total:
        raise SaleOperationError(
            "Captured payments must exactly equal the sale total."
        )

    for payment in normalised_payments:
        db.session.add(
            Payment(
                sale_id=sale.id,
                payment_reference=payment["payment_reference"],
                payment_method=payment["payment_method"],
                status="captured",
                amount=payment["amount"],
                currency_code="INR",
                received_by_id=cashier_id,
            )
        )

    sale.subtotal = subtotal
    sale.total_amount = total
    sale.status = "posted"
    sale.sold_at = datetime.now(timezone.utc)

    db.session.flush()

    return sale
