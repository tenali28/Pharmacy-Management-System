from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from pharmacy.extensions import db
from pharmacy.models import Payment, Sale, SaleLine, SaleLineAllocation
from tests.test_inventory_services import seed_receipt_line
from pharmacy.services.inventory import receive_goods_receipt_line


def test_sale_snapshots_allocations_and_payment_persist(app):
    with app.app_context():
        user, receipt_line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=receipt_line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sales-model-receipt",
        )
        sale = Sale(
            sale_number="SALE-MODEL-1",
            idempotency_key="sale-model-1",
            cashier_id=user.id,
            status="posted",
            subtotal=Decimal("11.00"),
            discount_amount=Decimal("1.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("10.00"),
        )
        db.session.add(sale)
        db.session.flush()
        line = SaleLine(
            sale_id=sale.id,
            line_number=1,
            medicine_id=batch.medicine_id,
            medicine_name_snapshot="Stock Medicine at time of sale",
            sku_snapshot="SKU-SNAPSHOT",
            quantity=Decimal("2.000"),
            unit_price=Decimal("5.5000"),
            unit_cost=Decimal("2.0000"),
            line_total=Decimal("11.00"),
        )
        db.session.add(line)
        db.session.flush()
        allocation = SaleLineAllocation(
            sale_line_id=line.id,
            inventory_batch_id=batch.id,
            quantity=Decimal("2.000"),
            unit_cost=Decimal("2.0000"),
            unit_price=Decimal("5.5000"),
        )
        payment = Payment(
            sale_id=sale.id,
            payment_method="upi",
            amount=Decimal("10.00"),
            received_by_id=user.id,
        )
        db.session.add_all([allocation, payment])
        db.session.commit()

        saved = db.session.get(Sale, sale.id)
        assert saved.total_amount == Decimal("10.00")
        assert saved.lines[0].medicine_name_snapshot == "Stock Medicine at time of sale"
        assert saved.lines[0].allocations[0].inventory_batch_id == batch.id
        assert saved.payments[0].payment_method == "upi"


def test_sale_total_must_match_components(app):
    with app.app_context():
        user, _ = seed_receipt_line()
        db.session.add(Sale(
            sale_number="SALE-BAD-TOTAL",
            idempotency_key="sale-bad-total",
            cashier_id=user.id,
            subtotal=Decimal("10.00"),
            discount_amount=Decimal("1.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("10.00"),
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_payment_amount_must_be_positive(app):
    with app.app_context():
        user, _ = seed_receipt_line()
        sale = Sale(
            sale_number="SALE-PAYMENT-TEST",
            idempotency_key="sale-payment-test",
            cashier_id=user.id,
            subtotal=Decimal("1.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("1.00"),
        )
        db.session.add(sale)
        db.session.flush()
        db.session.add(Payment(
            sale_id=sale.id,
            payment_method="cash",
            amount=Decimal("0.00"),
            received_by_id=user.id,
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
