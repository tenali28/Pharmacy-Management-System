from datetime import date, timedelta
from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import GoodsReceiptLine, InventoryMovement
from pharmacy.services.inventory import InventoryOperationError, consume_fefo_stock
from tests.test_inventory_services import seed_receipt_line
from pharmacy.services.inventory import receive_goods_receipt_line


def test_fefo_consumption_spans_batches_in_expiry_order(app):
    with app.app_context():
        user, first_line = seed_receipt_line()
        first_line.expiry_date = date.today() + timedelta(days=90)
        second_line = GoodsReceiptLine(
            goods_receipt=first_line.goods_receipt,
            purchase_order_line=first_line.purchase_order_line,
            line_number=2,
            batch_number="STOCK-BATCH-2",
            expiry_date=date.today() + timedelta(days=180),
            quantity_received=Decimal("20.000"),
            unit_cost=Decimal("2.1000"),
        )
        db.session.add(second_line)
        db.session.flush()
        first_batch = receive_goods_receipt_line(
            receipt_line_id=first_line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="fefo-receipt-1",
        )
        second_batch = receive_goods_receipt_line(
            receipt_line_id=second_line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="fefo-receipt-2",
        )
        movements = consume_fefo_stock(
            medicine_id=first_batch.medicine_id,
            quantity=Decimal("30.000"), sale_line_id=501,
            created_by_id=user.id, idempotency_key="sale-501",
        )
        db.session.commit()

        assert [movement.inventory_batch_id for movement in movements] == [
            first_batch.id, second_batch.id
        ]
        assert [movement.quantity_delta for movement in movements] == [
            Decimal("-25.000"), Decimal("-5.000")
        ]
        assert first_batch.quantity_remaining == Decimal("0.000")
        assert second_batch.quantity_remaining == Decimal("15.000")


def test_fefo_shortage_does_not_partially_consume_stock(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="fefo-receipt-short",
        )
        with pytest.raises(InventoryOperationError, match="Insufficient"):
            consume_fefo_stock(
                medicine_id=batch.medicine_id, quantity=Decimal("26.000"),
                sale_line_id=502, created_by_id=user.id,
                idempotency_key="sale-502",
            )
        db.session.rollback()
        assert batch.quantity_remaining == Decimal("25.000")
        assert InventoryMovement.query.filter_by(
            reference_type="sale_line", reference_id=502
        ).count() == 0



def test_mysql_concurrent_sales_cannot_oversell_one_batch(app):
    """InnoDB row locks must serialize competing stock consumption."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import func, select

    from pharmacy.models import InventoryBatch, Sale
    from pharmacy.services.sales import SaleOperationError, create_sale

    with app.app_context():
        if db.engine.dialect.name != "mysql":
            pytest.skip("This integration test requires MySQL/InnoDB row locking.")
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="mysql-concurrency-receipt",
        )
        medicine_id = batch.medicine_id
        user_id = user.id
        batch_id = batch.id
        db.session.commit()

    barrier = Barrier(2)

    def attempt(index):
        with app.app_context():
            barrier.wait(timeout=10)
            try:
                sale = create_sale(
                    sale_number=f"MYSQL-CONCURRENT-{index}",
                    cashier_id=user_id,
                    idempotency_key=f"mysql-concurrent-idem-{index}",
                    items=[{"medicine_id": medicine_id, "quantity": "15"}],
                    payments=[{"payment_method": "cash", "amount": "82.50"}],
                )
                db.session.commit()
                return ("posted", sale.id)
            except Exception as exc:
                db.session.rollback()
                if isinstance(exc, (SaleOperationError, InventoryOperationError)):
                    return ("rejected", str(exc))
                raise
            finally:
                db.session.remove()

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(attempt, (1, 2)))

    assert sorted(outcome[0] for outcome in outcomes) == ["posted", "rejected"]
    with app.app_context():
        batch = db.session.get(InventoryBatch, batch_id)
        posted_count = db.session.scalar(
            select(func.count(Sale.id)).where(Sale.status == "posted")
        )
        assert batch.quantity_remaining == Decimal("10.000")
        assert posted_count == 1
