
"""Supplier stock-return screens."""
from uuid import uuid4

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import (
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBatch,
    PurchaseOrder,
    SupplierReturn,
)
from ..services.inventory import InventoryOperationError
from ..services.supplier_returns import process_supplier_return
from .auth import permission_required


bp = Blueprint(
    "supplier_returns",
    __name__,
    url_prefix="/procurement/supplier-returns",
)


@bp.get("")
@login_required
@permission_required("procurement.manage")
def index():
    batches = db.session.scalars(
        select(InventoryBatch)
        .where(InventoryBatch.quantity_remaining > 0)
        .options(
            selectinload(InventoryBatch.medicine),
            selectinload(InventoryBatch.receipt_line)
            .selectinload(GoodsReceiptLine.goods_receipt)
            .selectinload(GoodsReceipt.purchase_order)
            .selectinload(PurchaseOrder.supplier),
        )
        .order_by(
            InventoryBatch.expiry_date.asc(),
            InventoryBatch.id.asc(),
        )
    ).all()

    history = db.session.scalars(
        select(SupplierReturn)
        .options(
            selectinload(SupplierReturn.supplier),
            selectinload(SupplierReturn.processed_by),
            selectinload(SupplierReturn.inventory_batch).selectinload(
                InventoryBatch.medicine
            ),
        )
        .order_by(
            SupplierReturn.created_at.desc(),
            SupplierReturn.id.desc(),
        )
        .limit(100)
    ).all()

    return render_template(
        "procurement/supplier_returns.html",
        batches=batches,
        history=history,
        tokens={batch.id: uuid4().hex for batch in batches},
    )


@bp.post("/batches/<int:batch_id>")
@login_required
@permission_required("procurement.manage")
def create(batch_id):
    try:
        process_supplier_return(
            batch_id=batch_id,
            quantity=request.form.get("quantity", ""),
            processed_by_id=current_user.id,
            reason=request.form.get("reason", ""),
            return_reference=request.form.get("return_reference"),
            idempotency_key=request.form.get("idempotency_key", ""),
        )

        db.session.commit()

        flash(
            "Supplier return posted and stock ledger updated.",
            "success",
        )

    except InventoryOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Could not post supplier return"
        )
        flash(
            "Supplier return could not be posted. No changes were committed.",
            "error",
        )

    return redirect(url_for("supplier_returns.index"))
