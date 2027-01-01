"""Inventory quarantine and inspection screens."""
from datetime import date
from uuid import uuid4

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import InventoryBatch, InventoryInspection
from ..services.inventory import (
    InventoryOperationError,
    inspect_quarantined_batch,
    quarantine_inventory_batch,
)
from .auth import permission_required


bp = Blueprint("inventory", __name__, url_prefix="/inventory")


@bp.get("/quarantine")
@login_required
@permission_required("inventory.inspect")
def quarantine():
    batches = db.session.scalars(
        select(InventoryBatch)
        .where(InventoryBatch.status == "quarantined")
        .options(selectinload(InventoryBatch.medicine))
        .order_by(InventoryBatch.expiry_date.asc(), InventoryBatch.id.asc())
    ).all()
    available_batches = db.session.scalars(
        select(InventoryBatch)
        .where(
            InventoryBatch.status == "available",
            InventoryBatch.quantity_remaining > 0,
            InventoryBatch.expiry_date >= date.today(),
        )
        .options(selectinload(InventoryBatch.medicine))
        .order_by(InventoryBatch.expiry_date.asc(), InventoryBatch.id.asc())
    ).all()
    inspections = db.session.scalars(
        select(InventoryInspection)
        .options(
            selectinload(InventoryInspection.inspected_by),
            selectinload(InventoryInspection.inventory_batch).selectinload(InventoryBatch.medicine),
        )
        .order_by(InventoryInspection.created_at.desc(), InventoryInspection.id.desc())
        .limit(100)
    ).all()
    return render_template(
        "inventory/quarantine.html",
        batches=batches,
        available_batches=available_batches,
        inspections=inspections,
        today=date.today(),
        idempotency_tokens={batch.id: uuid4().hex for batch in batches},
        quarantine_tokens={batch.id: uuid4().hex for batch in available_batches},
    )


@bp.post("/batches/<int:batch_id>/quarantine")
@login_required
@permission_required("inventory.inspect")
def quarantine_inventory_batch_route(batch_id):
    try:
        quarantine_inventory_batch(
            batch_id=batch_id,
            quarantined_by_id=current_user.id,
            reason=request.form.get("reason", ""),
            idempotency_key=request.form.get("idempotency_key", ""),
        )
        db.session.commit()
        flash("Batch moved into quarantine. The reason and responsible user were recorded.", "success")
    except InventoryOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not quarantine inventory batch")
        flash("The batch could not be quarantined. No changes were committed.", "error")
    return redirect(url_for("inventory.quarantine"))


@bp.post("/quarantine/<int:batch_id>/inspect")
@login_required
@permission_required("inventory.inspect")
def inspect_quarantine_batch(batch_id):
    try:
        inspect_quarantined_batch(
            batch_id=batch_id,
            inspected_by_id=current_user.id,
            decision=request.form.get("decision", ""),
            reason=request.form.get("reason", ""),
            idempotency_key=request.form.get("idempotency_key", ""),
        )
        db.session.commit()
        flash("Quarantine inspection recorded successfully.", "success")
    except InventoryOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not process quarantine inspection")
        flash("The quarantine inspection could not be completed. No changes were committed.", "error")
    return redirect(url_for("inventory.quarantine"))
