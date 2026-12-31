"""Supplier and purchase-order screens."""

from datetime import date

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import Medicine, PurchaseOrder, Supplier
from ..services.audit import record_audit_event
from ..services.catalog import CatalogOperationError, create_supplier, deactivate_catalog_record
from ..services.procurement import ProcurementOperationError, create_purchase_order, submit_purchase_order
from .auth import permission_required


bp = Blueprint("procurement", __name__, url_prefix="/procurement")


@bp.get("/suppliers")
@login_required
@permission_required("catalog.manage")
def suppliers():
    rows = db.session.scalars(
        select(Supplier).order_by(Supplier.is_active.desc(), Supplier.name.asc())
    ).all()
    return render_template("procurement/suppliers.html", suppliers=rows)


@bp.post("/suppliers")
@login_required
@permission_required("catalog.manage")
def create_supplier_route():
    try:
        supplier = create_supplier(
            supplier_code=request.form.get("supplier_code", ""),
            name=request.form.get("name", ""),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            address_line=request.form.get("address_line"),
            city=request.form.get("city"),
            state_region=request.form.get("state_region"),
            postal_code=request.form.get("postal_code"),
            notes=request.form.get("notes"),
        )
        record_audit_event(
            actor_id=current_user.id,
            action="catalog.supplier.created",
            entity_type="supplier",
            entity_id=supplier.id,
        )
        db.session.commit()
        flash("Supplier created successfully.", "success")
    except CatalogOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not create supplier")
        flash("The supplier could not be created. Check that its code is unique.", "error")
    return redirect(url_for("procurement.suppliers"))


@bp.post("/suppliers/<int:supplier_id>/deactivate")
@login_required
@permission_required("catalog.manage")
def deactivate_supplier(supplier_id):
    supplier = db.session.get(Supplier, supplier_id)
    if supplier is None:
        flash("Supplier was not found.", "error")
        return redirect(url_for("procurement.suppliers"))
    try:
        deactivate_catalog_record(supplier)
        record_audit_event(
            actor_id=current_user.id,
            action="catalog.supplier.deactivated",
            entity_type="supplier",
            entity_id=supplier.id,
        )
        db.session.commit()
        flash("Supplier deactivated. Existing purchase history is preserved.", "success")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not deactivate supplier")
        flash("The supplier could not be deactivated.", "error")
    return redirect(url_for("procurement.suppliers"))


@bp.get("/orders")
@login_required
@permission_required("procurement.manage")
def orders():
    rows = db.session.scalars(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.supplier), selectinload(PurchaseOrder.lines))
        .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
    ).all()
    return render_template("procurement/orders.html", orders=rows)


@bp.route("/orders/new", methods=["GET", "POST"])
@login_required
@permission_required("procurement.manage")
def new_order():
    suppliers = db.session.scalars(
        select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name)
    ).all()
    medicines = db.session.scalars(
        select(Medicine).where(Medicine.is_active.is_(True)).order_by(Medicine.name)
    ).all()

    if request.method == "POST":
        try:
            line_ids = request.form.getlist("medicine_id")
            quantities = request.form.getlist("quantity")
            costs = request.form.getlist("unit_cost")
            if not (len(line_ids) == len(quantities) == len(costs)):
                raise ProcurementOperationError("Purchase-order line data is incomplete.")
            lines = [
                {"medicine_id": int(medicine_id), "quantity": quantity, "unit_cost": cost}
                for medicine_id, quantity, cost in zip(line_ids, quantities, costs)
                if medicine_id.strip()
            ]
            expected_raw = request.form.get("expected_at", "").strip()
            expected_at = date.fromisoformat(expected_raw) if expected_raw else None
            order = create_purchase_order(
                order_number=request.form.get("order_number", ""),
                supplier_id=int(request.form.get("supplier_id", "")),
                lines=lines,
                created_by_id=current_user.id,
                expected_at=expected_at,
                notes=request.form.get("notes"),
            )
            db.session.commit()
            flash("Draft purchase order created.", "success")
            return redirect(url_for("procurement.orders"))
        except (ValueError, TypeError, ProcurementOperationError) as exc:
            db.session.rollback()
            flash(str(exc) or "Enter valid purchase-order details.", "error")
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Could not create purchase order")
            flash("The purchase order could not be created. Check the order number and details.", "error")

    return render_template(
        "procurement/new_order.html", suppliers=suppliers, medicines=medicines
    )


@bp.post("/orders/<int:order_id>/submit")
@login_required
@permission_required("procurement.manage")
def submit_order(order_id):
    try:
        submit_purchase_order(purchase_order_id=order_id, actor_id=current_user.id)
        db.session.commit()
        flash("Purchase order submitted. Its lines are now locked for receiving.", "success")
    except ProcurementOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not submit purchase order")
        flash("The purchase order could not be submitted.", "error")
    return redirect(url_for("procurement.orders"))
