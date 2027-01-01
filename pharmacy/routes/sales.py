"""Point-of-sale checkout, sales history and receipt routes."""

import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import Customer, InventoryBatch, Medicine, Sale, SaleLine
from ..services.audit import record_audit_event
from ..services.inventory import InventoryOperationError
from ..services.sales import SaleOperationError, create_sale
from .auth import permission_required


bp = Blueprint("sales", __name__, url_prefix="/sales")


def _checkout_products():
    """Return active medicines and their eligible FEFO batch price tiers."""

    medicines = db.session.scalars(
        select(Medicine)
        .where(Medicine.is_active.is_(True))
        .order_by(Medicine.name.asc(), Medicine.id.asc())
    ).all()

    batches = db.session.scalars(
        select(InventoryBatch)
        .where(
            InventoryBatch.status == "available",
            InventoryBatch.quantity_remaining > 0,
            InventoryBatch.expiry_date >= date.today(),
        )
        .order_by(
            InventoryBatch.expiry_date.asc(),
            InventoryBatch.received_at.asc(),
            InventoryBatch.id.asc(),
        )
    ).all()

    batches_by_medicine = {}

    for batch in batches:
        batches_by_medicine.setdefault(batch.medicine_id, []).append(batch)

    products = []

    for medicine in medicines:
        eligible_batches = batches_by_medicine.get(medicine.id, [])

        if not eligible_batches:
            continue

        available = sum(
            (batch.quantity_remaining for batch in eligible_batches),
            Decimal("0.000"),
        )

        products.append({
            "id": medicine.id,
            "name": medicine.name,
            "sku": medicine.sku or "",
            "generic_name": medicine.generic_name or "",
            "strength": medicine.strength or "",
            "unit": medicine.unit.code,
            "available_quantity": str(available),
            "price_tiers": [
                {
                    "quantity": str(batch.quantity_remaining),
                    "unit_price": str(batch.selling_price),
                }
                for batch in eligible_batches
            ],
        })

    return products


def _active_checkout_customers():
    """Return active customers in a predictable order for the POS selector."""
    return db.session.scalars(
        select(Customer)
        .where(Customer.is_active.is_(True))
        .order_by(Customer.full_name.asc(), Customer.id.asc())
    ).all()


@bp.get("/checkout")
@login_required
@permission_required("sales.create")
def checkout():
    products = _checkout_products()
    customers = _active_checkout_customers()

    return render_template(
        "sales/checkout.html",
        products=products,
        customers=customers,
        sale_number=f"POS-{uuid4().hex[:20].upper()}",
        idempotency_key=uuid4().hex,
    )


@bp.post("/checkout")
@login_required
@permission_required("sales.create")
def post_checkout():
    sale_number = request.form.get("sale_number", "").strip()
    idempotency_key = request.form.get("idempotency_key", "").strip()
    customer_id = request.form.get("customer_id") or None

    try:
        items = json.loads(request.form.get("items_json", ""))

        if not isinstance(items, list):
            raise SaleOperationError("Checkout items must be a valid list.")

        payment = {
            "payment_method": request.form.get("payment_method", ""),
            "amount": request.form.get("payment_amount", ""),
            "payment_reference": request.form.get("payment_reference") or None,
        }

        existing = db.session.scalar(
            select(Sale).where(
                Sale.idempotency_key == idempotency_key
            )
        )

        sale = create_sale(
            sale_number=sale_number,
            cashier_id=current_user.id,
            customer_id=customer_id,
            items=items,
            payments=[payment],
            idempotency_key=idempotency_key,
            notes=request.form.get("notes"),
        )

        # Do not create duplicate audit events on an identical retry.
        if existing is None:
            record_audit_event(
                actor_id=current_user.id,
                action="sales.sale.posted",
                entity_type="sale",
                entity_id=sale.id,
            )

        db.session.commit()

        flash(
            f"Sale {sale.sale_number} posted successfully.",
            "success",
        )

        return redirect(url_for("sales.index"))

    except (SaleOperationError, InventoryOperationError) as exc:
        db.session.rollback()
        flash(str(exc), "error")

    except (ValueError, TypeError, json.JSONDecodeError):
        db.session.rollback()
        flash("Checkout data is invalid. Please review the cart.", "error")

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not post point-of-sale transaction")
        flash(
            "The sale could not be posted. No changes were committed.",
            "error",
        )

    return redirect(url_for("sales.checkout"))


@bp.get("")
@login_required
@permission_required("sales.view")
def index():
    sales = db.session.scalars(
        select(Sale)
        .options(
            selectinload(Sale.cashier),
            selectinload(Sale.customer),
            selectinload(Sale.lines),
            selectinload(Sale.payments),
        )
        .order_by(Sale.created_at.desc(), Sale.id.desc())
        .limit(100)
    ).all()

    return render_template(
        "sales/index.html",
        sales=sales,
    )


@bp.get("/<int:sale_id>")
@login_required
@permission_required("sales.view")
def receipt(sale_id):
    """Display a read-only receipt for one recorded sale."""

    sale = db.session.scalar(
        select(Sale)
        .where(Sale.id == sale_id)
        .options(
            selectinload(Sale.cashier),
            selectinload(Sale.customer),
            selectinload(Sale.lines).selectinload(SaleLine.allocations),
            selectinload(Sale.payments),
        )
    )

    if sale is None:
        abort(404)

    return render_template(
        "sales/receipt.html",
        sale=sale,
    )
