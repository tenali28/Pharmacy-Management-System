from decimal import Decimal

import pytest
from sqlalchemy.exc import DBAPIError

from pharmacy.extensions import db
from pharmacy.models import InventoryBatch, InventoryMovement
from tests.test_inventory_models import build_procurement_fixture


def create_batch_and_user():
    user, medicine, receipt_line = build_procurement_fixture()

    batch = InventoryBatch(
        medicine=medicine,
        receipt_line=receipt_line,
        batch_number=receipt_line.batch_number,
        expiry_date=receipt_line.expiry_date,
        quantity_received=Decimal("10.000"),
        quantity_remaining=Decimal("10.000"),
        unit_cost=Decimal("1.0000"),
        selling_price=Decimal("2.0000"),
    )
    db.session.add(batch)
    db.session.flush()

    return user, batch


def create_movement(
    user,
    batch,
    movement_type="receipt",
    quantity_delta=Decimal("1.000"),
    quantity_after=Decimal("10.000"),
):
    return InventoryMovement(
        inventory_batch=batch,
        movement_type=movement_type,
        quantity_delta=quantity_delta,
        quantity_after=quantity_after,
        reference_type="integrity_test",
        reference_id=1,
        created_by=user,
        reason="Inventory movement integrity test",
    )


@pytest.mark.parametrize(
    ("movement_type", "quantity_delta"),
    [
        ("receipt", Decimal("-1.000")),
        ("customer_return", Decimal("-1.000")),
        ("reversal", Decimal("-1.000")),
        ("sale", Decimal("1.000")),
        ("supplier_return", Decimal("1.000")),
        ("write_off", Decimal("1.000")),
    ],
)
def test_inventory_movement_rejects_invalid_sign(
    app,
    movement_type,
    quantity_delta,
):
    with app.app_context():
        user, batch = create_batch_and_user()

        db.session.add(
            create_movement(
                user,
                batch,
                movement_type=movement_type,
                quantity_delta=quantity_delta,
            )
        )

        with pytest.raises(DBAPIError):
            db.session.commit()

        db.session.rollback()


def test_inventory_movement_rejects_negative_quantity_after(app):
    with app.app_context():
        user, batch = create_batch_and_user()

        db.session.add(
            create_movement(
                user,
                batch,
                movement_type="adjustment",
                quantity_delta=Decimal("-1.000"),
                quantity_after=Decimal("-0.001"),
            )
        )

        with pytest.raises(DBAPIError):
            db.session.commit()

        db.session.rollback()


@pytest.mark.parametrize(
    "quantity_delta",
    [
        Decimal("1.000"),
        Decimal("-1.000"),
    ],
)
def test_inventory_adjustment_allows_both_signs(app, quantity_delta):
    with app.app_context():
        user, batch = create_batch_and_user()

        movement = create_movement(
            user,
            batch,
            movement_type="adjustment",
            quantity_delta=quantity_delta,
        )
        db.session.add(movement)
        db.session.commit()

        saved = db.session.get(InventoryMovement, movement.id)
        assert saved.quantity_delta == quantity_delta


def test_persisted_inventory_movement_cannot_be_updated(app):
    with app.app_context():
        user, batch = create_batch_and_user()
        movement = create_movement(user, batch)

        db.session.add(movement)
        db.session.commit()

        movement.reason = "Attempted modification"

        with pytest.raises(
            ValueError,
            match="Inventory movements are immutable",
        ):
            db.session.commit()

        db.session.rollback()


def test_persisted_inventory_movement_cannot_be_deleted(app):
    with app.app_context():
        user, batch = create_batch_and_user()
        movement = create_movement(user, batch)

        db.session.add(movement)
        db.session.commit()

        db.session.delete(movement)

        with pytest.raises(
            ValueError,
            match="Inventory movements are immutable",
        ):
            db.session.commit()

        db.session.rollback()

        saved = db.session.get(InventoryMovement, movement.id)
        assert saved is not None