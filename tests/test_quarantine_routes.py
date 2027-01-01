from datetime import date, timedelta
from decimal import Decimal

from pharmacy.extensions import db
from pharmacy.models import (
    Category, GoodsReceipt, GoodsReceiptLine, InventoryBatch,
    InventoryInspection, Medicine, Permission, PurchaseOrder,
    PurchaseOrderLine, Role, Supplier, UnitOfMeasure, User,
)


def seed_quarantine_user(*, permission=True, batch_status="quarantined"):
    user = User(username="quarantine.route", display_name="Quarantine Reviewer")
    user.set_password("quarantine-route-password")
    role = Role(code="quarantine_route_role", name="Quarantine Route Role")
    role.permissions = (
        [Permission(code="inventory.inspect", description="Inspect quarantined inventory")]
        if permission else
        [Permission(code="catalog.view", description="View catalog")]
    )
    user.roles = [role]
    supplier = Supplier(supplier_code="QROUTE-SUP", name="Quarantine Route Supplier")
    category = Category(name="Quarantine Route Category")
    unit = UnitOfMeasure(code="QROUTE", label="Unit")
    db.session.add_all([user, role, supplier, category, unit])
    db.session.flush()

    medicine = Medicine(
        name="Quarantine Route Medicine", category=category, unit=unit,
        selling_price=Decimal("4.0000"),
    )
    db.session.add(medicine)
    db.session.flush()

    order = PurchaseOrder(
        order_number="QROUTE-PO-1", supplier=supplier,
        status="received", created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()
    order_line = PurchaseOrderLine(
        purchase_order=order, line_number=1, medicine=medicine,
        quantity_ordered=Decimal("8.000"), unit_cost=Decimal("2.0000"),
    )
    db.session.add(order_line)
    db.session.flush()
    receipt = GoodsReceipt(
        receipt_number="QROUTE-GR-1", purchase_order=order,
        received_by_id=user.id,
    )
    db.session.add(receipt)
    db.session.flush()
    receipt_line = GoodsReceiptLine(
        goods_receipt=receipt, purchase_order_line=order_line,
        line_number=1, batch_number="QROUTE-BATCH",
        expiry_date=date.today() + timedelta(days=90),
        quantity_received=Decimal("8.000"), unit_cost=Decimal("2.0000"),
    )
    db.session.add(receipt_line)
    db.session.flush()
    batch = InventoryBatch(
        medicine_id=medicine.id, goods_receipt_line_id=receipt_line.id,
        batch_number="QROUTE-BATCH", expiry_date=receipt_line.expiry_date,
        quantity_received=Decimal("8.000"), quantity_remaining=Decimal("8.000"),
        unit_cost=Decimal("2.0000"), selling_price=Decimal("4.0000"),
        status=batch_status,
    )
    db.session.add(batch)
    db.session.commit()
    return user.id, batch.id


def login(client):
    response = client.post("/auth/login", data={
        "username": "quarantine.route",
        "password": "quarantine-route-password",
    })
    assert response.status_code == 302


def test_quarantine_screen_requires_login(client):
    response = client.get("/inventory/quarantine")
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_quarantine_screen_requires_inspection_permission(client, app):
    with app.app_context():
        seed_quarantine_user(permission=False)
    login(client)
    assert client.get("/inventory/quarantine").status_code == 403


def test_quarantine_screen_lists_batches_and_history(client, app):
    with app.app_context():
        user_id, batch_id = seed_quarantine_user()
        db.session.add(InventoryInspection(
            inventory_batch_id=batch_id, decision="written_off",
            reason="Prior inspection record", idempotency_key="qroute-history-1",
            inspected_by_id=user_id,
        ))
        db.session.commit()
    login(client)
    response = client.get("/inventory/quarantine")
    assert response.status_code == 200
    assert b"QROUTE-BATCH" in response.data
    assert b"Prior inspection record" in response.data


def test_quarantine_route_moves_available_batch_into_quarantine(client, app):
    with app.app_context():
        user_id, batch_id = seed_quarantine_user(batch_status="available")
    login(client)
    response = client.post(f"/inventory/batches/{batch_id}/quarantine", data={
        "reason": "Supplier quality alert",
        "idempotency_key": "qroute-quarantine-1",
    })
    assert response.status_code == 302
    with app.app_context():
        batch = db.session.get(InventoryBatch, batch_id)
        event = InventoryInspection.query.filter_by(
            idempotency_key="qroute-quarantine-1"
        ).one()
        assert batch.status == "quarantined"
        assert event.decision == "quarantined"
        assert event.inspected_by_id == user_id


def test_quarantine_route_rejects_recalled_batch(client, app):
    with app.app_context():
        _, batch_id = seed_quarantine_user(batch_status="recalled")
    login(client)
    response = client.post(f"/inventory/batches/{batch_id}/quarantine", data={
        "reason": "Attempt to quarantine recalled batch",
        "idempotency_key": "qroute-recalled-1",
    })
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(InventoryBatch, batch_id).status == "recalled"
        assert InventoryInspection.query.filter_by(idempotency_key="qroute-recalled-1").count() == 0


def test_quarantine_release_route_posts_inspection(client, app):
    with app.app_context():
        user_id, batch_id = seed_quarantine_user()
    login(client)
    response = client.post(f"/inventory/quarantine/{batch_id}/inspect", data={
        "decision": "release", "reason": "Packaging and batch details verified",
        "idempotency_key": "qroute-release-1",
    })
    assert response.status_code == 302
    with app.app_context():
        batch = db.session.get(InventoryBatch, batch_id)
        inspection = InventoryInspection.query.filter_by(idempotency_key="qroute-release-1").one()
        assert batch.status == "available"
        assert inspection.decision == "released"
        assert inspection.inspected_by_id == user_id


def test_quarantine_invalid_decision_does_not_change_batch(client, app):
    with app.app_context():
        _, batch_id = seed_quarantine_user()
    login(client)
    response = client.post(f"/inventory/quarantine/{batch_id}/inspect", data={
        "decision": "approve", "reason": "Invalid decision", "idempotency_key": "qroute-invalid-1",
    })
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(InventoryBatch, batch_id).status == "quarantined"
        assert InventoryInspection.query.filter_by(idempotency_key="qroute-invalid-1").count() == 0


def test_quarantine_write_off_records_inspection(client, app):
    with app.app_context():
        _, batch_id = seed_quarantine_user()
    login(client)
    response = client.post(f"/inventory/quarantine/{batch_id}/inspect", data={
        "decision": "write_off", "reason": "Damaged packaging confirmed",
        "idempotency_key": "qroute-writeoff-1",
    })
    assert response.status_code == 302
    with app.app_context():
        batch = db.session.get(InventoryBatch, batch_id)
        assert batch.quantity_remaining == Decimal("0.000")
        assert batch.status == "depleted"
        assert InventoryInspection.query.filter_by(
            idempotency_key="qroute-writeoff-1", decision="written_off"
        ).count() == 1
