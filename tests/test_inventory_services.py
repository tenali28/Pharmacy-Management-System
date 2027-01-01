from datetime import date, timedelta
from decimal import Decimal

import pytest

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent, Category, GoodsReceipt, GoodsReceiptLine, InventoryBatch,
    InventoryInspection, InventoryMovement, Medicine,
    PurchaseOrder, PurchaseOrderLine, Supplier, UnitOfMeasure, User,
)
from pharmacy.services.inventory import (
    IdempotencyConflict, InventoryOperationError,
    adjust_batch_quantity, inspect_quarantined_batch,
    quarantine_inventory_batch, receive_goods_receipt_line,
)


def seed_receipt_line():
    user = User(username="stock.manager", display_name="Stock Manager")
    user.set_password("stock-manager-password")
    supplier = Supplier(supplier_code="SUP-STOCK", name="Stock Supplier")
    category = Category(name="Stock Category")
    unit = UnitOfMeasure(code="STOCK_UNIT", label="Unit")
    db.session.add_all([user, supplier, category, unit])
    db.session.flush()
    medicine = Medicine(name="Stock Medicine", category=category, unit=unit)
    db.session.add(medicine)
    db.session.flush()
    order = PurchaseOrder(
        order_number="PO-STOCK-1", supplier=supplier,
        status="submitted", created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()
    order_line = PurchaseOrderLine(
        purchase_order=order, line_number=1, medicine=medicine,
        quantity_ordered=Decimal("25.000"), unit_cost=Decimal("2.0000"),
    )
    db.session.add(order_line)
    db.session.flush()
    receipt = GoodsReceipt(
        receipt_number="GR-STOCK-1", purchase_order=order,
        received_by_id=user.id,
    )
    db.session.add(receipt)
    db.session.flush()
    line = GoodsReceiptLine(
        goods_receipt=receipt, purchase_order_line=order_line,
        line_number=1, batch_number="STOCK-BATCH-1",
        expiry_date=date.today() + timedelta(days=365),
        quantity_received=Decimal("25.000"), unit_cost=Decimal("2.0000"),
    )
    db.session.add(line)
    db.session.flush()
    return user, line


def test_receipt_service_creates_batch_and_ledger_atomically(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="receive-stock-1",
        )
        db.session.commit()
        assert batch.quantity_received == Decimal("25.000")
        assert batch.quantity_remaining == Decimal("25.000")
        assert InventoryMovement.query.filter_by(
            idempotency_key="receive-stock-1"
        ).count() == 1

        repeated = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="receive-stock-1",
        )
        assert repeated.id == batch.id
        assert InventoryMovement.query.filter_by(
            idempotency_key="receive-stock-1"
        ).count() == 1


def test_receipt_service_rejects_reused_key_for_different_receipt(app):
    with app.app_context():
        user, line = seed_receipt_line()
        receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="receive-stock-2",
        )
        db.session.flush()
        with pytest.raises(IdempotencyConflict):
            receive_goods_receipt_line(
                receipt_line_id=line.id, created_by_id=user.id,
                selling_price=Decimal("6.0000"), idempotency_key="receive-stock-2",
            )
        db.session.rollback()


def test_adjustment_updates_balance_and_ledger_together(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="receive-stock-3",
        )
        adjusted = adjust_batch_quantity(
            batch_id=batch.id, quantity_delta=Decimal("-3"),
            created_by_id=user.id, reason="Damaged during handling",
            idempotency_key="adjust-stock-3",
        )
        db.session.commit()
        assert adjusted.quantity_remaining == Decimal("22.000")
        movement = InventoryMovement.query.filter_by(idempotency_key="adjust-stock-3").one()
        assert movement.quantity_delta == Decimal("-3.000")
        assert movement.quantity_after == Decimal("22.000")


def test_adjustment_cannot_make_stock_negative(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="receive-stock-4",
        )
        with pytest.raises(InventoryOperationError, match="negative"):
            adjust_batch_quantity(
                batch_id=batch.id, quantity_delta=Decimal("-26"),
                created_by_id=user.id, reason="Invalid correction",
                idempotency_key="adjust-stock-4",
            )
        db.session.rollback()


def test_quantity_precision_is_rejected_instead_of_silently_rounded(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="precision-receipt",
        )
        with pytest.raises(InventoryOperationError, match="three decimal places"):
            adjust_batch_quantity(
                batch_id=batch.id, quantity_delta=Decimal("-0.0001"),
                created_by_id=user.id, reason="Precision boundary test",
                idempotency_key="precision-adjustment",
            )
        db.session.rollback()
        assert batch.quantity_remaining == Decimal("25.000")


def test_quarantine_service_moves_available_batch_and_is_idempotent(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="quarantine-receipt-1",
        )
        event = quarantine_inventory_batch(
            batch_id=batch.id, quarantined_by_id=user.id,
            reason="Supplier quality alert", idempotency_key="quarantine-event-1",
        )
        db.session.commit()

        assert event.decision == "quarantined"
        assert db.session.get(InventoryBatch, batch.id).status == "quarantined"
        assert AuditEvent.query.filter_by(
            action="inventory.quarantine.created", entity_id=batch.id
        ).count() == 1

        replay = quarantine_inventory_batch(
            batch_id=batch.id, quarantined_by_id=user.id,
            reason="Supplier quality alert", idempotency_key="quarantine-event-1",
        )
        assert replay.id == event.id
        assert InventoryInspection.query.filter_by(
            idempotency_key="quarantine-event-1"
        ).count() == 1


def test_quarantine_service_rejects_non_available_and_conflicting_replay(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="quarantine-receipt-2",
        )
        batch.status = "recalled"
        db.session.commit()

        with pytest.raises(InventoryOperationError, match="Only available"):
            quarantine_inventory_batch(
                batch_id=batch.id, quarantined_by_id=user.id,
                reason="Recall", idempotency_key="quarantine-recalled-1",
            )
        db.session.rollback()

        batch.status = "available"
        db.session.commit()
        quarantine_inventory_batch(
            batch_id=batch.id, quarantined_by_id=user.id,
            reason="Packaging issue", idempotency_key="quarantine-key-conflict",
        )
        db.session.commit()
        with pytest.raises(IdempotencyConflict):
            quarantine_inventory_batch(
                batch_id=batch.id, quarantined_by_id=user.id,
                reason="Different reason", idempotency_key="quarantine-key-conflict",
            )
        db.session.rollback()


def test_quarantine_inspection_releases_eligible_batch_and_is_idempotent(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="inspect-release-receipt",
        )
        batch.status = "quarantined"
        db.session.commit()

        inspection = inspect_quarantined_batch(
            batch_id=batch.id, inspected_by_id=user.id, decision="release",
            reason="Packaging and batch details verified", idempotency_key="inspect-release-001",
        )
        db.session.commit()

        assert inspection.decision == "released"
        assert db.session.get(InventoryBatch, batch.id).status == "available"
        assert InventoryInspection.query.filter_by(
            idempotency_key="inspect-release-001"
        ).count() == 1
        assert AuditEvent.query.filter_by(
            action="inventory.quarantine.released", entity_id=batch.id
        ).count() == 1

        replay = inspect_quarantined_batch(
            batch_id=batch.id, inspected_by_id=user.id, decision="release",
            reason="Packaging and batch details verified", idempotency_key="inspect-release-001",
        )
        assert replay.id == inspection.id


def test_quarantine_inspection_write_off_records_movement_and_audit(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="inspect-writeoff-receipt",
        )
        batch.status = "quarantined"
        db.session.commit()

        inspection = inspect_quarantined_batch(
            batch_id=batch.id, inspected_by_id=user.id, decision="write_off",
            reason="Seal damaged and contents unsuitable for sale", idempotency_key="inspect-writeoff-001",
        )
        db.session.commit()

        saved_batch = db.session.get(InventoryBatch, batch.id)
        movement = InventoryMovement.query.filter_by(
            idempotency_key="inspect-writeoff-001:writeoff"
        ).one()
        assert inspection.decision == "written_off"
        assert saved_batch.quantity_remaining == Decimal("0.000")
        assert saved_batch.status == "depleted"
        assert movement.movement_type == "write_off"
        assert movement.quantity_delta == Decimal("-25.000")
        assert movement.quantity_after == Decimal("0.000")
        assert AuditEvent.query.filter_by(
            action="inventory.quarantine.written_off", entity_id=batch.id
        ).count() == 1


def test_quarantine_inspection_rejects_expired_release_and_non_quarantined_batch(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id, created_by_id=user.id,
            selling_price=Decimal("5.5000"), idempotency_key="inspect-expired-receipt",
        )
        batch.status = "quarantined"
        batch.expiry_date = date.today() - timedelta(days=1)
        db.session.commit()

        with pytest.raises(InventoryOperationError, match="Expired stock"):
            inspect_quarantined_batch(
                batch_id=batch.id, inspected_by_id=user.id, decision="release",
                reason="Attempt to release expired stock", idempotency_key="inspect-expired-001",
            )
        db.session.rollback()
        assert batch.status == "quarantined"

        batch.expiry_date = date.today() + timedelta(days=30)
        batch.status = "available"
        db.session.commit()
        with pytest.raises(InventoryOperationError, match="Only quarantined"):
            inspect_quarantined_batch(
                batch_id=batch.id, inspected_by_id=user.id, decision="release",
                reason="Batch is not quarantined", idempotency_key="inspect-not-quarantined-001",
            )
        db.session.rollback()


def test_quarantine_write_off_cannot_be_restored_by_adjustment(app):
    with app.app_context():
        user, line = seed_receipt_line()
        batch = receive_goods_receipt_line(
            receipt_line_id=line.id,
            created_by_id=user.id,
            selling_price=Decimal("5.5000"),
            idempotency_key="quarantine-restock-receipt",
        )
        quarantine_inventory_batch(
            batch_id=batch.id,
            quarantined_by_id=user.id,
            reason="Supplier quality alert",
            idempotency_key="quarantine-restock-event",
        )
        db.session.flush()

        inspection = inspect_quarantined_batch(
            batch_id=batch.id,
            inspected_by_id=user.id,
            decision="write_off",
            reason="Damaged packaging confirmed",
            idempotency_key="quarantine-restock-inspection",
        )
        db.session.commit()

        assert inspection.decision == "written_off"
        saved = db.session.get(InventoryBatch, batch.id)
        assert saved.quantity_remaining == Decimal("0.000")
        assert saved.status == "depleted"

        with pytest.raises(InventoryOperationError):
            adjust_batch_quantity(
                batch_id=batch.id,
                quantity_delta=Decimal("1.000"),
                created_by_id=user.id,
                reason="Attempt to restore written-off quarantine stock",
                idempotency_key="quarantine-restock-attempt",
            )
        db.session.rollback()

        saved = db.session.get(InventoryBatch, batch.id)
        assert saved.quantity_remaining == Decimal("0.000")
        assert saved.status == "depleted"