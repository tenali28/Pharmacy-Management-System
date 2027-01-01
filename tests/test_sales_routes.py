from decimal import Decimal
from html.parser import HTMLParser

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent,
    InventoryBatch,
    InventoryMovement,
    Permission,
    Role,
    Sale,
    User,
)
from pharmacy.services.inventory import receive_goods_receipt_line
from tests.test_inventory_services import seed_receipt_line


class HiddenInputParser(HTMLParser):
    """Extract named input values without third-party HTML dependencies."""

    def __init__(self):
        super().__init__()
        self.inputs = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "input":
            return

        attributes = dict(attrs)
        name = attributes.get("name")
        value = attributes.get("value", "")

        if name:
            self.inputs[name] = value


def _prepare_cashier():
    user, receipt_line = seed_receipt_line()

    role = Role(
        code="pos_test_cashier",
        name="POS test cashier",
    )
    role.permissions = [
        Permission(
            code="sales.create",
            description="Create point-of-sale transactions",
        ),
        Permission(
            code="sales.view",
            description="View sales and receipts",
        ),
    ]
    user.roles = [role]

    db.session.flush()

    batch = receive_goods_receipt_line(
        receipt_line_id=receipt_line.id,
        created_by_id=user.id,
        selling_price=Decimal("5.5000"),
        idempotency_key="pos-route-receipt-001",
    )

    db.session.commit()

    return user, batch


def _login(client, username, password="stock-manager-password"):
    response = client.post(
        "/auth/login",
        data={
            "username": username,
            "password": password,
        },
    )
    assert response.status_code == 302


def test_checkout_requires_login(client):
    response = client.get("/sales/checkout")

    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_checkout_requires_sales_create_permission(client, app):
    with app.app_context():
        user = User(
            username="pos.viewer",
            display_name="POS Viewer",
        )
        user.set_password("correct-horse-battery")

        role = Role(
            code="pos_view_only",
            name="POS view only",
        )
        role.permissions = [
            Permission(
                code="sales.view",
                description="View sales",
            )
        ]

        user.roles = [role]
        db.session.add(user)
        db.session.commit()

    _login(client, "pos.viewer", "correct-horse-battery")

    assert client.get("/sales/checkout").status_code == 403
    assert client.post("/sales/checkout").status_code == 403


def test_checkout_displays_eligible_medicine_and_sales_history(client, app):
    with app.app_context():
        user, batch = _prepare_cashier()
        username = user.username
        medicine_name = batch.medicine.name

    _login(client, username)

    response = client.get("/sales/checkout")

    assert response.status_code == 200
    assert medicine_name.encode() in response.data
    assert b"Point of sale" in response.data

    history = client.get("/sales")

    assert history.status_code == 200
    assert b"No sales recorded" in history.data


def test_checkout_posts_sale_and_records_payment_and_audit(client, app):
    with app.app_context():
        user, batch = _prepare_cashier()
        username = user.username
        batch_id = batch.id
        medicine_id = batch.medicine_id

    _login(client, username)

    checkout = client.get("/sales/checkout")
    assert checkout.status_code == 200

    parser = HiddenInputParser()
    parser.feed(checkout.get_data(as_text=True))

    assert "sale_number" in parser.inputs
    assert "idempotency_key" in parser.inputs

    sale_number = parser.inputs["sale_number"]
    idempotency_key = parser.inputs["idempotency_key"]

    assert sale_number
    assert idempotency_key

    response = client.post(
        "/sales/checkout",
        data={
            "sale_number": sale_number,
            "idempotency_key": idempotency_key,
            "items_json": (
                '[{"medicine_id": %d, "quantity": "2.000"}]'
                % medicine_id
            ),
            "payment_method": "cash",
            "payment_amount": "11.00",
            "payment_reference": "",
            "notes": "Route checkout test",
        },
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/sales")

    with app.app_context():
        sale = Sale.query.filter_by(sale_number=sale_number).one()
        saved_batch = db.session.get(InventoryBatch, batch_id)

        assert sale.status == "posted"
        assert sale.total_amount == Decimal("11.00")
        assert len(sale.lines) == 1
        assert len(sale.payments) == 1
        assert sale.payments[0].payment_method == "cash"
        assert sale.payments[0].status == "captured"

        assert saved_batch.quantity_remaining == Decimal("23.000")

        assert InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).count() == 1

        assert AuditEvent.query.filter_by(
            action="sales.sale.posted",
            entity_id=sale.id,
        ).count() == 1

    history = client.get("/sales")

    assert history.status_code == 200
    assert sale_number.encode() in history.data


def test_checkout_payment_mismatch_rolls_back_sale_and_stock(client, app):
    with app.app_context():
        user, batch = _prepare_cashier()
        username = user.username
        batch_id = batch.id
        medicine_id = batch.medicine_id

    _login(client, username)

    response = client.post(
        "/sales/checkout",
        data={
            "sale_number": "POS-ROUTE-MISMATCH",
            "idempotency_key": "pos-route-mismatch-001",
            "items_json": (
                '[{"medicine_id": %d, "quantity": "2.000"}]'
                % medicine_id
            ),
            "payment_method": "cash",
            "payment_amount": "10.00",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        saved_batch = db.session.get(InventoryBatch, batch_id)

        assert saved_batch.quantity_remaining == Decimal("25.000")
        assert Sale.query.count() == 0

        assert InventoryMovement.query.filter_by(
            movement_type="sale",
            reference_type="sale_line",
        ).count() == 0


def test_checkout_insufficient_stock_rolls_back_sale(client, app):
    with app.app_context():
        user, batch = _prepare_cashier()
        username = user.username
        batch_id = batch.id
        medicine_id = batch.medicine_id

    _login(client, username)

    response = client.post(
        "/sales/checkout",
        data={
            "sale_number": "POS-ROUTE-SHORTAGE",
            "idempotency_key": "pos-route-shortage-001",
            "items_json": (
                '[{"medicine_id": %d, "quantity": "100.000"}]'
                % medicine_id
            ),
            "payment_method": "cash",
            "payment_amount": "550.00",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        saved_batch = db.session.get(InventoryBatch, batch_id)

        assert saved_batch.quantity_remaining == Decimal("25.000")
        assert Sale.query.count() == 0
