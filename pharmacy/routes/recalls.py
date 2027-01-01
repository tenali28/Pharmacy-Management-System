"""Inventory batch recall management."""
from uuid import uuid4

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import InventoryBatch, InventoryRecall
from ..services.inventory import InventoryOperationError
from ..services.recalls import recall_inventory_batch
from .auth import permission_required


bp = Blueprint("recalls", __name__, url_prefix="/inventory/recalls")


@bp.get("")
@login_required
@permission_required("inventory.inspect")
def index():
    eligible_batches = db.session.scalars(
        select(InventoryBatch)
        .where(
            InventoryBatch.status.in_({"available", "quarantined"}),
            InventoryBatch.quantity_remaining > 0,
        )
        .options(selectinload(InventoryBatch.medicine))
        .order_by(InventoryBatch.expiry_date.asc(), InventoryBatch.id.asc())
    ).all()
    recalls = db.session.scalars(
        select(InventoryRecall)
        .options(
            selectinload(InventoryRecall.recalled_by),
            selectinload(InventoryRecall.inventory_batch).selectinload(InventoryBatch.medicine),
        )
        .order_by(InventoryRecall.created_at.desc(), InventoryRecall.id.desc())
        .limit(100)
    ).all()
    return render_template(
        "inventory/recalls.html",
        eligible_batches=eligible_batches,
        recalls=recalls,
        tokens={batch.id: uuid4().hex for batch in eligible_batches},
    )


@bp.post("/batches/<int:batch_id>")
@login_required
@permission_required("inventory.inspect")
def create(batch_id):
    try:
        recall_inventory_batch(
            batch_id=batch_id,
            recalled_by_id=current_user.id,
            reason=request.form.get("reason", ""),
            idempotency_key=request.form.get("idempotency_key", ""),
        )
        db.session.commit()
        flash("Batch recalled. It is no longer eligible for sale.", "success")
    except InventoryOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not recall inventory batch")
        flash("The batch could not be recalled. No changes were committed.", "error")
    return redirect(url_for("recalls.index"))
