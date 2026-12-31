from datetime import date, timedelta
from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent, Category, GoodsReceipt, InventoryBatch, InventoryMovement,
    Medicine, PurchaseOrder, PurchaseOrderLine, Supplier, UnitOfMeasure, User,
)
from pharmacy.services.receiving import GoodsReceivingError, post_goods_receipt


def seed_order():
    user = User(username="receiving.owner", display_name="Receiving Owner")
    user.set_password("receiving-test-password")
    supplier = Supplier(supplier_code="SUP-RECEIVE", name="Receiving Supplier")
    category = Category(name="Receiving Category")
    unit = UnitOfMeasure(code="RECEIVE_UNIT", label="Unit")
    db.session.add_all([user, supplier, category, unit])
    db.session.flush()
    medicine = Medicine(
        name="Receiving Medicine", category=category, unit=unit,
        selling_price=Decimal("7.5000"),
    )
    db.session.add(medicine)
    db.session.flush()
    order = PurchaseOrder(
        order_number="PO-RECEIVE-001", supplier=supplier,
        status="submitted", created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()
    line = PurchaseOrderLine(
        purchase_order=order, line_number=1, medicine=medicine,
        quantity_ordered=Decimal("10.000"), unit_cost=Decimal("3.2500"),
    )
    db.session.add(line)
    db.session.commit()
    return user, order, line, medicine


def receipt_line(line, quantity, batch="BATCH-RECEIVE-1"):
    return {
        "purchase_order_line_id": line.id,
        "batch_number": batch,
        "manufacture_date": date.today() - timedelta(days=30),
        "expiry_date": date.today() + timedelta(days=365),
        "quantity_received": quantity,
        "unit_cost": "3.4000",
        "selling_price": "7.9000",
    }


def test_partial_receipts_create_batches_and_complete_order(app):
    with app.app_context():
        user, order, line, medicine = seed_order()
        assert InventoryBatch.query.count() == 0
        assert InventoryMovement.query.count() == 0
        first = post_goods_receipt(
            purchase_order_id=order.id, receipt_number="GR-RECEIVE-001",
            supplier_invoice_number="INV-001", received_by_id=user.id,
            lines=[receipt_line(line, "4.000", "BATCH-ONE")],
        )
        db.session.commit()
        assert first.lines[0].quantity_received == Decimal("4.000")
        assert db.session.get(PurchaseOrder, order.id).status == "partially_received"
        assert db.session.query(InventoryBatch).filter_by(medicine_id=medicine.id).one().quantity_remaining == Decimal("4.000")

        second = post_goods_receipt(
            purchase_order_id=order.id, receipt_number="GR-RECEIVE-002",
            supplier_invoice_number="INV-002", received_by_id=user.id,
            lines=[receipt_line(line, "6.000", "BATCH-TWO")],
        )
        db.session.commit()
        assert second.id != first.id
        assert db.session.get(PurchaseOrder, order.id).status == "received"
        assert InventoryBatch.query.filter_by(medicine_id=medicine.id).count() == 2
        assert InventoryMovement.query.filter_by(movement_type="receipt").count() == 2
        assert AuditEvent.query.filter_by(action="procurement.goods_receipt.posted").count() == 2


def test_receipt_rejects_over_receipt_without_adding_stock(app):
    with app.app_context():
        user, order, line, medicine = seed_order()
        with pytest.raises(GoodsReceivingError, match="exceeds the outstanding"):
            post_goods_receipt(
                purchase_order_id=order.id, receipt_number="GR-OVER",
                supplier_invoice_number=None, received_by_id=user.id,
                lines=[receipt_line(line, "10.001", "BATCH-OVER")],
            )
        db.session.rollback()
        assert GoodsReceipt.query.count() == 0
        assert InventoryBatch.query.count() == 0
        assert InventoryMovement.query.count() == 0


def test_receipt_rejects_expired_stock(app):
    with app.app_context():
        user, order, line, medicine = seed_order()
        data = receipt_line(line, "2.000", "BATCH-EXPIRED")
        data["expiry_date"] = date.today() - timedelta(days=1)
        with pytest.raises(GoodsReceivingError, match="expired"):
            post_goods_receipt(
                purchase_order_id=order.id, receipt_number="GR-EXPIRED",
                supplier_invoice_number=None, received_by_id=user.id, lines=[data],
            )
        db.session.rollback()
        assert InventoryBatch.query.count() == 0


def test_receipt_rejects_duplicate_batch_for_medicine(app):
    with app.app_context():
        user, order, line, medicine = seed_order()
        post_goods_receipt(
            purchase_order_id=order.id, receipt_number="GR-DUP-1",
            supplier_invoice_number=None, received_by_id=user.id,
            lines=[receipt_line(line, "2.000", "SAME-BATCH")],
        )
        db.session.commit()
        # A second PO is needed to test the global medicine/batch uniqueness rule.
        second_order = PurchaseOrder(
            order_number="PO-RECEIVE-002", supplier=order.supplier,
            status="submitted", created_by_id=user.id,
        )
        db.session.add(second_order)
        db.session.flush()
        second_line = PurchaseOrderLine(
            purchase_order=second_order, line_number=1, medicine=medicine,
            quantity_ordered=Decimal("2.000"), unit_cost=Decimal("3.2500"),
        )
        db.session.add(second_line)
        db.session.commit()
        with pytest.raises(GoodsReceivingError, match="batch number already exists"):
            post_goods_receipt(
                purchase_order_id=second_order.id, receipt_number="GR-DUP-2",
                supplier_invoice_number=None, received_by_id=user.id,
                lines=[receipt_line(second_line, "1.000", "SAME-BATCH")],
            )
        db.session.rollback()
        assert GoodsReceipt.query.filter_by(receipt_number="GR-DUP-2").count() == 0
