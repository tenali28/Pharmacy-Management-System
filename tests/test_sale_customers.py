from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import Customer, Sale
from pharmacy.services.inventory import IdempotencyConflict
from pharmacy.services.sales import SaleOperationError, create_sale
from tests.test_inventory_services import seed_receipt_line


def _prepare_sale(customer_id=None, *, idempotency_key="sale-customer-test-001"):
    user, receipt_line = seed_receipt_line()

    from pharmacy.services.inventory import receive_goods_receipt_line

    batch = receive_goods_receipt_line(
        receipt_line_id=receipt_line.id,
        created_by_id=user.id,
        selling_price=Decimal("5.5000"),
        idempotency_key=f"{idempotency_key}-receipt",
    )

    sale = create_sale(
        sale_number=f"POS-{idempotency_key[:20]}",
        cashier_id=user.id,
        customer_id=customer_id,
        idempotency_key=idempotency_key,
        items=[
            {
                "medicine_id": batch.medicine_id,
                "quantity": "2.000",
            }
        ],
        payments=[
            {
                "payment_method": "cash",
                "amount": "11.00",
            }
        ],
    )

    return sale, batch


def _create_customer(*, is_active=True):
    customer = Customer(
        customer_code="CUST-SALE-TEST-001",
        full_name="Customer Sale Test",
        is_active=is_active,
    )
    db.session.add(customer)
    db.session.flush()
    return customer


def test_sale_can_be_associated_with_active_customer(app):
    with app.app_context():
        customer = _create_customer()
        customer_id = customer.id

        sale, _ = _prepare_sale(
            customer_id,
            idempotency_key="sale-customer-active-001",
        )
        sale_id = sale.id
        db.session.commit()

        saved_sale = db.session.get(Sale, sale_id)
        assert saved_sale.customer_id == customer_id


def test_sale_rejects_inactive_customer_without_posting(app):
    with app.app_context():
        customer = _create_customer(is_active=False)
        customer_id = customer.id

        user, receipt_line = seed_receipt_line()

        from pharmacy.services.inventory import receive_goods_receipt_line
        from pharmacy.models import InventoryBatch

        batch = receive_goods_receipt_line(
            receipt_line_id=receipt_line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-customer-inactive-receipt",
        )
        batch_id = batch.id
        medicine_id = batch.medicine_id
        db.session.commit()

        with pytest.raises(
            SaleOperationError,
            match="does not exist or is inactive",
        ):
            create_sale(
                sale_number="POS-CUSTOMER-INACTIVE",
                cashier_id=user.id,
                customer_id=customer_id,
                idempotency_key="sale-customer-inactive-001",
                items=[{"medicine_id": medicine_id, "quantity": "2.000"}],
                payments=[{"payment_method": "cash", "amount": "11.00"}],
            )

        db.session.rollback()

        assert Sale.query.count() == 0
        assert (
            db.session.get(InventoryBatch, batch_id).quantity_remaining
            == Decimal("25.000")
        )


def test_sale_rejects_unknown_customer_id(app):
    with app.app_context():
        user, receipt_line = seed_receipt_line()

        from pharmacy.services.inventory import receive_goods_receipt_line

        batch = receive_goods_receipt_line(
            receipt_line_id=receipt_line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="sale-customer-unknown-receipt",
        )
        medicine_id = batch.medicine_id
        db.session.commit()

        with pytest.raises(
            SaleOperationError,
            match="does not exist or is inactive",
        ):
            create_sale(
                sale_number="POS-CUSTOMER-UNKNOWN",
                cashier_id=user.id,
                customer_id=999999,
                idempotency_key="sale-customer-unknown-001",
                items=[{"medicine_id": medicine_id, "quantity": "2.000"}],
                payments=[{"payment_method": "cash", "amount": "11.00"}],
            )

        db.session.rollback()
        assert Sale.query.count() == 0


def test_idempotency_rejects_changed_customer(app):
    with app.app_context():
        first_customer = _create_customer()
        first_customer_id = first_customer.id

        second_customer = Customer(
            customer_code="CUST-SALE-TEST-002",
            full_name="Second Customer",
            is_active=True,
        )
        db.session.add(second_customer)
        db.session.flush()
        second_customer_id = second_customer.id

        sale, batch = _prepare_sale(
            first_customer_id,
            idempotency_key="sale-customer-replay-001",
        )
        sale_id = sale.id
        sale_number = sale.sale_number
        cashier_id = sale.cashier_id
        medicine_id = batch.medicine_id
        db.session.commit()

        with pytest.raises(
            IdempotencyConflict,
            match="different sale request",
        ):
            create_sale(
                sale_number=sale_number,
                cashier_id=cashier_id,
                customer_id=second_customer_id,
                idempotency_key="sale-customer-replay-001",
                items=[{"medicine_id": medicine_id, "quantity": "2.000"}],
                payments=[{"payment_method": "cash", "amount": "11.00"}],
            )

        db.session.rollback()

        saved_sale = db.session.get(Sale, sale_id)
        assert saved_sale.customer_id == first_customer_id


def test_walk_in_sale_remains_supported(app):
    with app.app_context():
        sale, _ = _prepare_sale(
            customer_id=None,
            idempotency_key="sale-customer-walkin-001",
        )
        sale_id = sale.id
        db.session.commit()

        saved_sale = db.session.get(Sale, sale_id)
        assert saved_sale.customer_id is None
