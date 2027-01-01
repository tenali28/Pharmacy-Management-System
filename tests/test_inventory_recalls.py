from datetime import date, timedelta
from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent, Category, GoodsReceipt, GoodsReceiptLine, InventoryBatch,
    InventoryRecall, Medicine, Permission, PurchaseOrder, PurchaseOrderLine,
    Role, Supplier, UnitOfMeasure, User,
)
from pharmacy.services.inventory import (
    IdempotencyConflict,
    InventoryOperationError,
    adjust_batch_quantity,
)
from pharmacy.services.recalls import recall_inventory_batch


def seed_batch(status="available"):
    user = User(username="recall.manager", display_name="Recall Manager")
    user.set_password("recall-manager-password")
    supplier = Supplier(supplier_code="RECALL-SUP", name="Recall Supplier")
    category = Category(name="Recall Category")
    unit = UnitOfMeasure(code="RECALL_UNIT", label="Unit")
    db.session.add_all([user, supplier, category, unit])
    db.session.flush()
    medicine = Medicine(name="Recall Medicine", category=category, unit=unit)
    db.session.add(medicine)
    db.session.flush()
    order = PurchaseOrder(
        order_number="RECALL-PO-1", supplier=supplier,
        status="received", created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()
    order_line = PurchaseOrderLine(
        purchase_order=order, line_number=1, medicine=medicine,
        quantity_ordered=Decimal("12.000"), unit_cost=Decimal("3.0000"),
    )
    db.session.add(order_line)
    db.session.flush()
    receipt = GoodsReceipt(
        receipt_number="RECALL-GR-1", purchase_order=order,
        received_by_id=user.id,
    )
    db.session.add(receipt)
    db.session.flush()
    receipt_line = GoodsReceiptLine(
        goods_receipt=receipt, purchase_order_line=order_line,
        line_number=1, batch_number="RECALL-BATCH",
        expiry_date=date.today() + timedelta(days=180),
        quantity_received=Decimal("12.000"), unit_cost=Decimal("3.0000"),
    )
    db.session.add(receipt_line)
    db.session.flush()
    batch = InventoryBatch(
        medicine_id=medicine.id, goods_receipt_line_id=receipt_line.id,
        batch_number="RECALL-BATCH", expiry_date=receipt_line.expiry_date,
        quantity_received=Decimal("12.000"), quantity_remaining=Decimal("9.000"),
        unit_cost=Decimal("3.0000"), selling_price=Decimal("5.0000"),
        status=status,
    )
    db.session.add(batch)
    db.session.flush()
    return user, batch


def test_recall_available_batch_is_audited_idempotent_and_preserves_quantity(app):
    with app.app_context():
        user, batch = seed_batch()
        event = recall_inventory_batch(
            batch_id=batch.id, recalled_by_id=user.id,
            reason="Manufacturer recall notice R-2027-01",
            idempotency_key="recall-service-001",
        )
        db.session.commit()

        saved = db.session.get(InventoryBatch, batch.id)
        assert saved.status == "recalled"
        assert saved.quantity_remaining == Decimal("9.000")
        assert event.reason == "Manufacturer recall notice R-2027-01"
        assert event.recalled_by_id == user.id
        assert AuditEvent.query.filter_by(
            action="inventory.batch.recalled", entity_id=batch.id
        ).count() == 1

        replay = recall_inventory_batch(
            batch_id=batch.id, recalled_by_id=user.id,
            reason="Manufacturer recall notice R-2027-01",
            idempotency_key="recall-service-001",
        )
        assert replay.id == event.id
        assert InventoryRecall.query.filter_by(idempotency_key="recall-service-001").count() == 1


def test_recall_can_escalate_quarantined_batch(app):
    with app.app_context():
        user, batch = seed_batch(status="quarantined")
        recall_inventory_batch(
            batch_id=batch.id, recalled_by_id=user.id,
            reason="Regulatory recall notice", idempotency_key="recall-quarantine-1",
        )
        db.session.commit()
        assert db.session.get(InventoryBatch, batch.id).status == "recalled"


def test_recall_rejects_invalid_state_and_conflicting_idempotency_replay(app):
    with app.app_context():
        user, batch = seed_batch(status="depleted")
        with pytest.raises(InventoryOperationError, match="Only available or quarantined"):
            recall_inventory_batch(
                batch_id=batch.id, recalled_by_id=user.id,
                reason="Recall", idempotency_key="recall-invalid-state",
            )
        db.session.rollback()

        user, batch = seed_batch(status="available")
        recall_inventory_batch(
            batch_id=batch.id, recalled_by_id=user.id,
            reason="First reason", idempotency_key="recall-conflict-1",
        )
        db.session.commit()
        with pytest.raises(IdempotencyConflict):
            recall_inventory_batch(
                batch_id=batch.id, recalled_by_id=user.id,
                reason="Changed reason", idempotency_key="recall-conflict-1",
            )
        db.session.rollback()


def test_positive_adjustment_cannot_restore_recalled_batch_to_available(app):
    with app.app_context():
        user, batch = seed_batch(status="recalled")
        adjust_batch_quantity(
            batch_id=batch.id, quantity_delta=Decimal("1.000"),
            created_by_id=user.id, reason="Inventory count correction",
            idempotency_key="recall-positive-adjust-1",
        )
        db.session.commit()
        saved = db.session.get(InventoryBatch, batch.id)
        assert saved.status == "recalled"
        assert saved.quantity_remaining == Decimal("10.000")


def test_recalled_batch_cannot_be_restocked_after_full_write_off(app):
    with app.app_context():
        user, batch = seed_batch()

        recall_inventory_batch(
            batch_id=batch.id,
            recalled_by_id=user.id,
            reason="Manufacturer recall notice",
            idempotency_key="recall-writeoff-sequence-1",
        )
        db.session.flush()

        adjust_batch_quantity(
            batch_id=batch.id,
            quantity_delta=Decimal("-9.000"),
            created_by_id=user.id,
            reason="Write off recalled stock",
            idempotency_key="recall-writeoff-sequence-1-writeoff",
            movement_type="write_off",
        )
        db.session.flush()

        saved = db.session.get(InventoryBatch, batch.id)
        assert saved.quantity_remaining == Decimal("0.000")
        assert saved.status == "depleted"

        with pytest.raises(InventoryOperationError):
            adjust_batch_quantity(
                batch_id=batch.id,
                quantity_delta=Decimal("1.000"),
                created_by_id=user.id,
                reason="Attempt to restore recalled stock",
                idempotency_key="recall-writeoff-sequence-1-restock",
            )

        db.session.rollback()


def test_recall_route_requires_login_permission_and_records_history(client, app):
    with app.app_context():
        user, batch = seed_batch()
        role = Role(code="recall_route_role", name="Recall Route Role")
        role.permissions = [Permission(code="inventory.inspect", description="Manage inventory safety")]
        user.roles = [role]
        db.session.commit()
        batch_id = batch.id
        user_id = user.id

    assert client.get("/inventory/recalls").status_code == 302
    login = client.post("/auth/login", data={
        "username": "recall.manager", "password": "recall-manager-password",
    })
    assert login.status_code == 302
    response = client.post(f"/inventory/recalls/batches/{batch_id}", data={
        "reason": "Supplier recall bulletin SR-77",
        "idempotency_key": "recall-route-001",
    })
    assert response.status_code == 302
    with app.app_context():
        saved = db.session.get(InventoryBatch, batch_id)
        event = InventoryRecall.query.filter_by(idempotency_key="recall-route-001").one()
        assert saved.status == "recalled"
        assert event.recalled_by_id == user_id
        assert event.reason == "Supplier recall bulletin SR-77"
