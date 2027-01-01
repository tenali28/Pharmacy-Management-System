from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError

from pharmacy.extensions import db
from pharmacy.models import (
    Category, GoodsReceipt, GoodsReceiptLine, InventoryBatch,
    InventoryMovement, Medicine, PurchaseOrder, PurchaseOrderLine,
    Role, UnitOfMeasure, User, Supplier,
)


def build_procurement_fixture():
    user = User(username="buyer.one", display_name="Buyer One")
    user.set_password("buyer-password-long")
    supplier = Supplier(supplier_code="SUP-100", name="Wholesale Supplier")
    category = Category(name="Antibiotics")
    unit = UnitOfMeasure(code="CAPSULE", label="Capsule")
    db.session.add_all([user, supplier, category, unit])
    db.session.flush()
    medicine = Medicine(
        sku="MED-100", name="Example Capsule", category=category,
        unit=unit, selling_price=Decimal("8.0000"),
    )
    db.session.add(medicine)
    db.session.flush()
    order = PurchaseOrder(
        order_number="PO-2027-0001", supplier=supplier,
        status="submitted", created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()
    order_line = PurchaseOrderLine(
        purchase_order=order, line_number=1, medicine=medicine,
        quantity_ordered=Decimal("50.000"), unit_cost=Decimal("3.2500"),
    )
    db.session.add(order_line)
    db.session.flush()
    receipt = GoodsReceipt(
        receipt_number="GR-2027-0001", purchase_order=order,
        received_by_id=user.id,
    )
    db.session.add(receipt)
    db.session.flush()
    receipt_line = GoodsReceiptLine(
        goods_receipt=receipt, purchase_order_line=order_line,
        line_number=1, batch_number="BATCH-001",
        manufacture_date=date(2026, 10, 1), expiry_date=date(2028, 10, 1),
        quantity_received=Decimal("20.000"), unit_cost=Decimal("3.2500"),
    )
    db.session.add(receipt_line)
    db.session.flush()
    return user, medicine, receipt_line


def test_procurement_batch_and_ledger_relationships(app):
    with app.app_context():
        user, medicine, receipt_line = build_procurement_fixture()
        batch = InventoryBatch(
            medicine=medicine, receipt_line=receipt_line,
            batch_number=receipt_line.batch_number,
            manufacture_date=receipt_line.manufacture_date,
            expiry_date=receipt_line.expiry_date,
            quantity_received=Decimal("20.000"),
            quantity_remaining=Decimal("20.000"),
            unit_cost=Decimal("3.2500"),
            selling_price=Decimal("8.0000"),
        )
        db.session.add(batch)
        db.session.flush()
        movement = InventoryMovement(
            inventory_batch=batch, movement_type="receipt",
            quantity_delta=Decimal("20.000"), quantity_after=Decimal("20.000"),
            reference_type="goods_receipt_line", reference_id=receipt_line.id,
            created_by=user, idempotency_key="receipt-line-1",
        )
        db.session.add(movement)
        db.session.commit()

        saved_batch = db.session.get(InventoryBatch, batch.id)
        assert saved_batch.medicine.name == "Example Capsule"
        assert saved_batch.quantity_remaining == Decimal("20.000")
        assert saved_batch.receipt_line.batch_number == "BATCH-001"
        assert saved_batch.unit_cost == Decimal("3.2500")
        assert movement.quantity_after == Decimal("20.000")


def test_inventory_batch_rejects_negative_balance(app):
    with app.app_context():
        user, medicine, receipt_line = build_procurement_fixture()
        batch = InventoryBatch(
            medicine=medicine, receipt_line=receipt_line,
            batch_number=receipt_line.batch_number,
            expiry_date=receipt_line.expiry_date,
            quantity_received=Decimal("10.000"),
            quantity_remaining=Decimal("-1.000"),
            unit_cost=Decimal("1.0000"), selling_price=Decimal("2.0000"),
        )
        db.session.add(batch)
        with pytest.raises(DBAPIError):
            db.session.commit()
        db.session.rollback()


def test_inventory_batch_rejects_balance_above_received(app):
    with app.app_context():
        user, medicine, receipt_line = build_procurement_fixture()
        batch = InventoryBatch(
            medicine=medicine,
            receipt_line=receipt_line,
            batch_number=receipt_line.batch_number,
            expiry_date=receipt_line.expiry_date,
            quantity_received=Decimal("10.000"),
            quantity_remaining=Decimal("10.001"),
            unit_cost=Decimal("1.0000"),
            selling_price=Decimal("2.0000"),
        )
        db.session.add(batch)

        with pytest.raises(DBAPIError):
            db.session.commit()

        db.session.rollback()


def test_inventory_movement_requires_nonzero_delta(app):
    with app.app_context():
        user, medicine, receipt_line = build_procurement_fixture()
        batch = InventoryBatch(
            medicine=medicine, receipt_line=receipt_line,
            batch_number=receipt_line.batch_number,
            expiry_date=receipt_line.expiry_date,
            quantity_received=Decimal("10.000"),
            quantity_remaining=Decimal("10.000"),
            unit_cost=Decimal("1.0000"), selling_price=Decimal("2.0000"),
        )
        db.session.add(batch)
        db.session.flush()
        db.session.add(InventoryMovement(
            inventory_batch=batch, movement_type="receipt",
            quantity_delta=Decimal("0.000"), quantity_after=Decimal("10.000"),
            reference_type="test", reference_id=1, created_by=user,
        ))
        with pytest.raises(DBAPIError):
            db.session.commit()
        db.session.rollback()
