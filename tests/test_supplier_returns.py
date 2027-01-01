
from datetime import date, timedelta
from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent,
    Category,
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBatch,
    InventoryMovement,
    Permission,
    Medicine,
    PurchaseOrder,
    PurchaseOrderLine,
    Role,
    Supplier,
    SupplierReturn,
    UnitOfMeasure,
    User,
)
from pharmacy.services.inventory import (
    IdempotencyConflict,
    InventoryOperationError,
)
from pharmacy.services.supplier_returns import process_supplier_return


def seed_batch(status="available"):
    user = User(
        username="supplier.returner",
        display_name="Supplier Returner",
    )
    user.set_password("supplier-return-password")

    supplier = Supplier(
        supplier_code="SUP-RETURN",
        name="Original Supplier",
    )

    category = Category(name="Return Category")
    unit = UnitOfMeasure(
        code="RETURN_UNIT",
        label="Unit",
    )

    db.session.add_all([
        user,
        supplier,
        category,
        unit,
    ])
    db.session.flush()

    medicine = Medicine(
        name="Return Medicine",
        category=category,
        unit=unit,
    )
    db.session.add(medicine)
    db.session.flush()

    order = PurchaseOrder(
        order_number="PO-RETURN-1",
        supplier=supplier,
        status="received",
        created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()

    order_line = PurchaseOrderLine(
        purchase_order=order,
        line_number=1,
        medicine=medicine,
        quantity_ordered=Decimal("20.000"),
        unit_cost=Decimal("4.0000"),
    )
    db.session.add(order_line)
    db.session.flush()

    receipt = GoodsReceipt(
        receipt_number="GR-RETURN-1",
        purchase_order=order,
        received_by_id=user.id,
    )
    db.session.add(receipt)
    db.session.flush()

    receipt_line = GoodsReceiptLine(
        goods_receipt=receipt,
        purchase_order_line=order_line,
        line_number=1,
        batch_number="RETURN-BATCH",
        expiry_date=date.today() + timedelta(days=180),
        quantity_received=Decimal("20.000"),
        unit_cost=Decimal("4.0000"),
    )
    db.session.add(receipt_line)
    db.session.flush()

    batch = InventoryBatch(
        medicine_id=medicine.id,
        goods_receipt_line_id=receipt_line.id,
        batch_number="RETURN-BATCH",
        expiry_date=receipt_line.expiry_date,
        quantity_received=Decimal("20.000"),
        quantity_remaining=Decimal("12.000"),
        unit_cost=Decimal("4.0000"),
        selling_price=Decimal("6.0000"),
        status=status,
    )
    db.session.add(batch)
    db.session.flush()

    return user, supplier, batch


def test_supplier_return_reduces_batch_and_records_original_supplier_and_ledger(app):
    with app.app_context():
        user, supplier, batch = seed_batch()

        result = process_supplier_return(
            batch_id=batch.id,
            quantity="3.500",
            processed_by_id=user.id,
            reason="Damaged packaging",
            return_reference="RMA-100",
            idempotency_key="supplier-return-001",
        )
        db.session.commit()

        saved = db.session.get(InventoryBatch, batch.id)

        movement = InventoryMovement.query.filter_by(
            idempotency_key="supplier-return-001:movement"
        ).one()

        assert result.supplier_id == supplier.id
        assert saved.quantity_remaining == Decimal("8.500")

        assert movement.movement_type == "supplier_return"
        assert movement.quantity_delta == Decimal("-3.500")
        assert movement.quantity_after == Decimal("8.500")
        assert movement.reference_type == "supplier_return"
        assert movement.reference_id == result.id

        assert AuditEvent.query.filter_by(
            action="procurement.supplier_return.posted",
            entity_id=result.id,
        ).count() == 1


def test_supplier_return_is_idempotent_and_rejects_conflicting_replay(app):
    with app.app_context():
        user, supplier, batch = seed_batch()

        args = dict(
            batch_id=batch.id,
            quantity="2.000",
            processed_by_id=user.id,
            reason="Incorrect item",
            return_reference="RMA-101",
            idempotency_key="supplier-return-idem",
        )

        first = process_supplier_return(**args)
        db.session.commit()

        replay = process_supplier_return(**args)

        assert replay.id == first.id

        assert SupplierReturn.query.filter_by(
            idempotency_key="supplier-return-idem"
        ).count() == 1

        assert InventoryMovement.query.filter_by(
            idempotency_key="supplier-return-idem:movement"
        ).count() == 1

        with pytest.raises(IdempotencyConflict):
            process_supplier_return(
                **{**args, "quantity": "1.000"}
            )

        db.session.rollback()


@pytest.mark.parametrize(
    "status",
    ["quarantined", "recalled", "expired"],
)
def test_supplier_return_can_remove_restricted_stock_without_releasing_it(
    app,
    status,
):
    with app.app_context():
        user, supplier, batch = seed_batch(status=status)

        process_supplier_return(
            batch_id=batch.id,
            quantity="2.000",
            processed_by_id=user.id,
            reason="Supplier instructed return",
            idempotency_key=f"supplier-return-{status}",
        )

        db.session.commit()

        saved = db.session.get(InventoryBatch, batch.id)

        assert saved.quantity_remaining == Decimal("10.000")
        assert saved.status == status


def test_supplier_return_rejects_over_return_and_invalid_precision(app):
    with app.app_context():
        user, supplier, batch = seed_batch()

        batch_id = batch.id

        # Commit the fixture independently so that rolling back a rejected
        # operation cannot remove the seeded inventory batch.
        db.session.commit()

        with pytest.raises(
            InventoryOperationError,
            match="exceeds",
        ):
            process_supplier_return(
                batch_id=batch_id,
                quantity="12.001",
                processed_by_id=user.id,
                reason="Over-return test",
                idempotency_key="supplier-return-over",
            )

        db.session.rollback()

        with pytest.raises(
            InventoryOperationError,
            match="three decimal places",
        ):
            process_supplier_return(
                batch_id=batch_id,
                quantity="1.0001",
                processed_by_id=user.id,
                reason="Precision test",
                idempotency_key="supplier-return-precision",
            )

        db.session.rollback()

        saved = db.session.get(InventoryBatch, batch_id)

        assert saved is not None
        assert saved.quantity_remaining == Decimal("12.000")

        assert SupplierReturn.query.count() == 0

        assert InventoryMovement.query.filter_by(
            movement_type="supplier_return"
        ).count() == 0


def test_supplier_return_route_is_permission_protected_and_posts_return(
    client,
    app,
):
    with app.app_context():
        user, supplier, batch = seed_batch()

        role = Role(
            code="supplier_return_role",
            name="Supplier Return Role",
        )

        role.permissions = [
            Permission(
                code="procurement.manage",
                description="Manage procurement",
            )
        ]

        user.roles = [role]

        db.session.commit()

        batch_id = batch.id
        supplier_id = supplier.id

    # Unauthenticated users must not access supplier returns.
    assert client.get(
        "/procurement/supplier-returns"
    ).status_code == 302

    login = client.post(
        "/auth/login",
        data={
            "username": "supplier.returner",
            "password": "supplier-return-password",
        },
    )

    assert login.status_code == 302

    # Authenticated users with procurement.manage can view the page.
    page = client.get("/procurement/supplier-returns")

    assert page.status_code == 200

    response = client.post(
        f"/procurement/supplier-returns/batches/{batch_id}",
        data={
            "quantity": "1.250",
            "reason": "Incorrect delivery",
            "return_reference": "RMA-ROUTE-1",
            "idempotency_key": "supplier-return-route-1",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        result = SupplierReturn.query.filter_by(
            idempotency_key="supplier-return-route-1"
        ).one()

        assert result.supplier_id == supplier_id
        assert result.quantity == Decimal("1.250")
