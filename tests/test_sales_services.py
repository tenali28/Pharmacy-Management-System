
from datetime import date, timedelta
from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import (
    GoodsReceiptLine, InventoryBatch, InventoryMovement, Medicine,
    PurchaseOrderLine, Sale, SaleLine, SaleLineAllocation, Payment,
)
from pharmacy.services.inventory import (
    IdempotencyConflict,
    receive_goods_receipt_line,
)
from pharmacy.services.sales import SaleOperationError, create_sale
from tests.test_inventory_services import seed_receipt_line


def _seed_two_medicines():
    user, first_line = seed_receipt_line()

    second_medicine = Medicine(
        name="Second Stock Medicine",
        category=first_line.purchase_order_line.medicine.category,
        unit=first_line.purchase_order_line.medicine.unit,
    )

    db.session.add(second_medicine)
    db.session.flush()

    second_order_line = PurchaseOrderLine(
        purchase_order=first_line.purchase_order_line.purchase_order,
        line_number=2,
        medicine=second_medicine,
        quantity_ordered=Decimal("10.000"),
        unit_cost=Decimal("3.0000"),
    )

    db.session.add(second_order_line)
    db.session.flush()

    second_line = GoodsReceiptLine(
        goods_receipt=first_line.goods_receipt,
        purchase_order_line=second_order_line,
        line_number=2,
        batch_number="SECOND-BATCH-1",
        expiry_date=date.today() + timedelta(days=300),
        quantity_received=Decimal("10.000"),
        unit_cost=Decimal("3.0000"),
    )

    db.session.add(second_line)
    db.session.flush()

    return user, first_line, second_line


def test_multi_item_sale_posts_payments_allocations_and_stock_ledger(app):
    with app.app_context():
        user, first_line, second_line = _seed_two_medicines()

        first_batch = receive_goods_receipt_line(
            receipt_line_id=first_line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-test-receipt-1",
        )

        second_batch = receive_goods_receipt_line(
            receipt_line_id=second_line.id,
            created_by_id=user.id,
            selling_price=Decimal("8.0000"),
            idempotency_key="sale-test-receipt-2",
        )

        sale = create_sale(
            sale_number="POS-TEST-001",
            cashier_id=user.id,
            idempotency_key="pos-test-idem-001",
            items=[
                {
                    "medicine_id": first_batch.medicine_id,
                    "quantity": "3",
                },
                {
                    "medicine_id": second_batch.medicine_id,
                    "quantity": "2",
                },
            ],
            payments=[
                {
                    "payment_method": "upi",
                    "amount": "32.50",
                    "payment_reference": "UPI-TEST-1",
                }
            ],
        )

        db.session.commit()

        assert sale.status == "posted"
        assert sale.subtotal == Decimal("32.50")
        assert sale.total_amount == Decimal("32.50")
        assert len(sale.lines) == 2
        assert len(sale.payments) == 1
        assert sale.payments[0].status == "captured"
        assert first_batch.quantity_remaining == Decimal("22.000")
        assert second_batch.quantity_remaining == Decimal("8.000")
        assert SaleLineAllocation.query.count() == 2

        assert InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).count() == 2

        assert all(line.medicine_name_snapshot for line in sale.lines)


def test_sale_replay_with_same_idempotency_key_returns_existing_sale(app):
    with app.app_context():
        user, line = seed_receipt_line()

        batch = receive_goods_receipt_line(
            receipt_line_id=line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-replay-receipt",
        )

        request = dict(
            sale_number="POS-REPLAY-001",
            cashier_id=user.id,
            idempotency_key="pos-replay-001",
            items=[
                {
                    "medicine_id": batch.medicine_id,
                    "quantity": "2",
                }
            ],
            payments=[
                {
                    "payment_method": "cash",
                    "amount": "11.00",
                }
            ],
            notes="Original checkout note",
        )

        first = create_sale(**request)
        db.session.commit()

        second = create_sale(**request)

        assert second.id == first.id
        assert second.notes == "Original checkout note"
        assert Sale.query.count() == 1

        assert InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).count() == 1


def test_sale_rejects_replay_with_changed_notes(app):
    with app.app_context():
        user, line = seed_receipt_line()

        batch = receive_goods_receipt_line(
            receipt_line_id=line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-notes-receipt",
        )

        request = dict(
            sale_number="POS-NOTES-001",
            cashier_id=user.id,
            idempotency_key="pos-notes-001",
            items=[
                {
                    "medicine_id": batch.medicine_id,
                    "quantity": "2",
                }
            ],
            payments=[
                {
                    "payment_method": "cash",
                    "amount": "11.00",
                }
            ],
            notes="Original note",
        )

        original = create_sale(**request)
        db.session.commit()

        changed_request = {
            **request,
            "notes": "Changed note",
        }

        with pytest.raises(
            IdempotencyConflict,
            match="different sale request",
        ):
            create_sale(**changed_request)

        db.session.rollback()

        saved_sale = db.session.get(Sale, original.id)

        assert saved_sale.notes == "Original note"
        assert Sale.query.count() == 1
        assert InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).count() == 1


def test_sale_rejects_payment_mismatch_without_committing_stock(app):
    with app.app_context():
        user, line = seed_receipt_line()

        batch = receive_goods_receipt_line(
            receipt_line_id=line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-payment-receipt",
        )

        batch_id = batch.id
        db.session.commit()

        with pytest.raises(SaleOperationError, match="exactly equal"):
            create_sale(
                sale_number="POS-PAYMENT-001",
                cashier_id=user.id,
                idempotency_key="pos-payment-001",
                items=[
                    {
                        "medicine_id": batch.medicine_id,
                        "quantity": "2",
                    }
                ],
                payments=[
                    {
                        "payment_method": "cash",
                        "amount": "10.00",
                    }
                ],
            )

        db.session.rollback()

        assert (
            db.session.get(InventoryBatch, batch_id).quantity_remaining
            == Decimal("25.000")
        )
        assert Sale.query.count() == 0

        assert InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).count() == 0


def test_sale_rejects_insufficient_stock_and_requires_caller_rollback(app):
    with app.app_context():
        user, line = seed_receipt_line()

        batch = receive_goods_receipt_line(
            receipt_line_id=line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-shortage-receipt",
        )

        batch_id = batch.id
        db.session.commit()

        with pytest.raises(Exception, match="Insufficient eligible"):
            create_sale(
                sale_number="POS-SHORT-001",
                cashier_id=user.id,
                idempotency_key="pos-short-001",
                items=[
                    {
                        "medicine_id": batch.medicine_id,
                        "quantity": "26",
                    }
                ],
                payments=[
                    {
                        "payment_method": "cash",
                        "amount": "143.00",
                    }
                ],
            )

        db.session.rollback()

        assert (
            db.session.get(InventoryBatch, batch_id).quantity_remaining
            == Decimal("25.000")
        )
        assert Sale.query.count() == 0
        assert SaleLine.query.count() == 0
