from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import Category, Medicine, PurchaseOrder, Role, Supplier, UnitOfMeasure, User
from pharmacy.services.procurement import (
    ProcurementOperationError,
    create_purchase_order,
    submit_purchase_order,
)


def seed_records():
    role = Role(code="owner", name="Owner", is_system=True)
    user = User(username="procurement-owner", display_name="Procurement Owner")
    user.set_password("A-secure-test-password-2027")
    user.roles = [role]
    category = Category(name="General")
    unit = UnitOfMeasure(code="UNIT", label="Unit")
    supplier = Supplier(supplier_code="SUP-001", name="Test Supplier")
    medicine = Medicine(name="Test Medicine", category=category, unit=unit, selling_price=Decimal("10.0000"))
    db.session.add_all([role, user, category, unit, supplier, medicine])
    db.session.flush()
    return user, supplier, medicine


def test_create_and_submit_purchase_order(app):
    with app.app_context():
        user, supplier, medicine = seed_records()
        order = create_purchase_order(
            order_number="PO-TEST-001",
            supplier_id=supplier.id,
            lines=[{"medicine_id": medicine.id, "quantity": "12.500", "unit_cost": "4.2500"}],
            created_by_id=user.id,
        )
        assert order.status == "draft"
        assert len(order.lines) == 1
        assert order.lines[0].quantity_ordered == Decimal("12.500")
        submit_purchase_order(purchase_order_id=order.id, actor_id=user.id)
        db.session.commit()
        saved = db.session.get(PurchaseOrder, order.id)
        assert saved.status == "submitted"
        assert saved.lines[0].unit_cost == Decimal("4.2500")


@pytest.mark.parametrize("quantity", ["0", "-1", "1.0001", "NaN", "bad"])
def test_purchase_order_rejects_invalid_quantity(app, quantity):
    with app.app_context():
        user, supplier, medicine = seed_records()
        with pytest.raises(ProcurementOperationError):
            create_purchase_order(
                order_number="PO-INVALID",
                supplier_id=supplier.id,
                lines=[{"medicine_id": medicine.id, "quantity": quantity, "unit_cost": "1.0000"}],
                created_by_id=user.id,
            )
        db.session.rollback()


def test_purchase_order_rejects_duplicate_medicine_lines(app):
    with app.app_context():
        user, supplier, medicine = seed_records()
        line = {"medicine_id": medicine.id, "quantity": "1.000", "unit_cost": "1.0000"}
        with pytest.raises(ProcurementOperationError, match="only once"):
            create_purchase_order(
                order_number="PO-DUPLICATE",
                supplier_id=supplier.id,
                lines=[line, line],
                created_by_id=user.id,
            )


def test_submitted_purchase_order_cannot_be_submitted_again(app):
    with app.app_context():
        user, supplier, medicine = seed_records()
        order = create_purchase_order(
            order_number="PO-ONCE",
            supplier_id=supplier.id,
            lines=[{"medicine_id": medicine.id, "quantity": "1", "unit_cost": "0"}],
            created_by_id=user.id,
        )
        submit_purchase_order(purchase_order_id=order.id, actor_id=user.id)
        with pytest.raises(ProcurementOperationError, match="Only draft"):
            submit_purchase_order(purchase_order_id=order.id, actor_id=user.id)
