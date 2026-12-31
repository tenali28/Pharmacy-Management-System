"""Medicine catalog management screens."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import Category, Medicine, UnitOfMeasure
from ..services.audit import record_audit_event
from ..services.catalog import (
    CatalogOperationError, create_category, create_medicine, create_unit,
    deactivate_catalog_record,
)
from .auth import permission_required

bp = Blueprint("catalog", __name__, url_prefix="/catalog")


@bp.get("/medicines")
@login_required
@permission_required("catalog.view")
def medicines():
    rows = db.session.scalars(
        select(Medicine).options(
            selectinload(Medicine.category), selectinload(Medicine.unit)
        ).order_by(Medicine.is_active.desc(), Medicine.name.asc())
    ).all()
    categories = db.session.scalars(
        select(Category).order_by(Category.is_active.desc(), Category.name.asc())
    ).all()
    units = db.session.scalars(
        select(UnitOfMeasure).order_by(UnitOfMeasure.is_active.desc(), UnitOfMeasure.code.asc())
    ).all()
    return render_template(
        "catalog/medicines.html", medicines=rows, categories=categories, units=units,
        active_categories=[item for item in categories if item.is_active],
        active_units=[item for item in units if item.is_active],
    )


@bp.post("/categories")
@login_required
@permission_required("catalog.manage")
def create_category_route():
    try:
        item = create_category(
            name=request.form.get("name", ""), description=request.form.get("description")
        )
        record_audit_event(
            actor_id=current_user.id, action="catalog.category.created",
            entity_type="category", entity_id=item.id,
        )
        db.session.commit()
        flash("Category created successfully.", "success")
    except CatalogOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not create category")
        flash("The category could not be created. Check that its name is unique.", "error")
    return redirect(url_for("catalog.medicines"))


@bp.post("/units")
@login_required
@permission_required("catalog.manage")
def create_unit_route():
    try:
        item = create_unit(
            code=request.form.get("code", ""), label=request.form.get("label", "")
        )
        record_audit_event(
            actor_id=current_user.id, action="catalog.unit.created",
            entity_type="unit_of_measure", entity_id=item.id,
        )
        db.session.commit()
        flash("Unit of measure created successfully.", "success")
    except CatalogOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not create unit")
        flash("The unit could not be created. Check that its code is unique.", "error")
    return redirect(url_for("catalog.medicines"))


@bp.post("/medicines")
@login_required
@permission_required("catalog.manage")
def create_medicine_route():
    try:
        item = create_medicine(
            name=request.form.get("name", ""),
            category_id=int(request.form.get("category_id", "")),
            unit_id=int(request.form.get("unit_id", "")),
            selling_price=request.form.get("selling_price", ""),
            reorder_level=request.form.get("reorder_level") or "0",
            sku=request.form.get("sku"), brand_name=request.form.get("brand_name"),
            generic_name=request.form.get("generic_name"), strength=request.form.get("strength"),
            dosage_form=request.form.get("dosage_form"), barcode=request.form.get("barcode"),
        )
        record_audit_event(
            actor_id=current_user.id, action="catalog.medicine.created",
            entity_type="medicine", entity_id=item.id,
        )
        db.session.commit()
        flash("Medicine added to the catalog.", "success")
    except (ValueError, TypeError, CatalogOperationError) as exc:
        db.session.rollback()
        flash(str(exc) or "Enter valid medicine details.", "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not create medicine")
        flash("The medicine could not be created. Check SKU, barcode, and details.", "error")
    return redirect(url_for("catalog.medicines"))


@bp.post("/medicines/<int:medicine_id>/deactivate")
@login_required
@permission_required("catalog.manage")
def deactivate_medicine(medicine_id):
    item = db.session.get(Medicine, medicine_id)
    if item is None:
        flash("Medicine was not found.", "error")
        return redirect(url_for("catalog.medicines"))
    try:
        deactivate_catalog_record(item)
        record_audit_event(
            actor_id=current_user.id, action="catalog.medicine.deactivated",
            entity_type="medicine", entity_id=item.id,
        )
        db.session.commit()
        flash("Medicine deactivated. Existing transaction history is preserved.", "success")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not deactivate medicine")
        flash("The medicine could not be deactivated.", "error")
    return redirect(url_for("catalog.medicines"))
