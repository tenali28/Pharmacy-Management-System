from datetime import date, timedelta
from decimal import Decimal

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent, Category, InventoryBatch, InventoryMovement, Medicine,
    Permission, PurchaseOrder, PurchaseOrderLine, Role, Supplier,
    UnitOfMeasure, User,
)


def seed_receiving_user():
    user = User(username="receiving.route", display_name="Receiving Staff")
    user.set_password("receiving-route-password")
    role = Role(code="receiving_route_role", name="Receiving Route Role")
    role.permissions = [Permission(code="procurement.manage", description="Manage procurement")]
    user.roles = [role]
    supplier = Supplier(supplier_code="SUP-ROUTE", name="Route Supplier")
    category = Category(name="Route Category")
    unit = UnitOfMeasure(code="ROUTE_UNIT", label="Unit")
    db.session.add_all([user, role, supplier, category, unit])
    db.session.flush()
    medicine = Medicine(
        name="Route Medicine", category=category, unit=unit,
        selling_price=Decimal("8.0000"),
    )
    db.session.add(medicine)
    db.session.flush()
    order = PurchaseOrder(
        order_number="PO-ROUTE-001", supplier=supplier,
        status="submitted", created_by_id=user.id,
    )
    db.session.add(order)
    db.session.flush()
    line = PurchaseOrderLine(
        purchase_order=order, line_number=1, medicine=medicine,
        quantity_ordered=Decimal("5.000"), unit_cost=Decimal("3.0000"),
    )
    db.session.add(line)
    db.session.commit()
    return order.id, line.id


def test_receiving_screen_requires_login(client):
    response = client.get("/procurement/orders/1/receive")
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_receiving_route_posts_batch_and_updates_order(client, app):
    with app.app_context():
        order_id, line_id = seed_receiving_user()
    login = client.post("/auth/login", data={
        "username": "receiving.route",
        "password": "receiving-route-password",
    })
    assert login.status_code == 302

    page = client.get(f"/procurement/orders/{order_id}/receive")
    assert page.status_code == 200
    assert b"Receive PO-ROUTE-001" in page.data

    response = client.post(f"/procurement/orders/{order_id}/receive", data={
        "receipt_number": "GR-ROUTE-001",
        f"quantity_{line_id}": "5.000",
        f"batch_{line_id}": "ROUTE-BATCH-1",
        f"manufacture_{line_id}": (date.today() - timedelta(days=20)).isoformat(),
        f"expiry_{line_id}": (date.today() + timedelta(days=300)).isoformat(),
        f"cost_{line_id}": "3.1000",
        f"price_{line_id}": "8.2500",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/procurement/orders")

    with app.app_context():
        order = db.session.get(PurchaseOrder, order_id)
        assert order.status == "received"
        batch = InventoryBatch.query.filter_by(batch_number="ROUTE-BATCH-1").one()
        assert batch.quantity_remaining == Decimal("5.000")
        assert batch.unit_cost == Decimal("3.1000")
        assert batch.selling_price == Decimal("8.2500")
        assert InventoryMovement.query.filter_by(movement_type="receipt").count() == 1
        assert AuditEvent.query.filter_by(action="procurement.goods_receipt.posted").count() == 1


def test_receiving_permission_is_required(client, app):
    with app.app_context():
        user = User(username="receiving.viewer", display_name="Viewer")
        user.set_password("receiving-route-password")
        role = Role(code="receiving_view_role", name="Receiving Viewer")
        role.permissions = [Permission(code="catalog.view", description="View catalog")]
        user.roles = [role]
        db.session.add_all([user, role])
        db.session.commit()
    client.post("/auth/login", data={
        "username": "receiving.viewer",
        "password": "receiving-route-password",
    })
    assert client.get("/procurement/orders/1/receive").status_code == 403
