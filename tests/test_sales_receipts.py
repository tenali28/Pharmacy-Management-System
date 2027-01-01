
from decimal import Decimal

from pharmacy.extensions import db
from pharmacy.models import Permission, Role, Sale, User
from pharmacy.services.sales import create_sale
from tests.test_sales_routes import _login, _prepare_cashier


def _create_test_sale():
    user, batch = _prepare_cashier()

    sale = create_sale(
        sale_number="POS-RECEIPT-TEST-001",
        cashier_id=user.id,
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
        idempotency_key="pos-receipt-test-key-001",
        notes="Receipt route test",
    )

    db.session.commit()

    return user, sale


def test_receipt_requires_login(client):
    response = client.get("/sales/1")

    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_receipt_requires_sales_view_permission(client, app):
    with app.app_context():
        user = User(
            username="receipt.noaccess",
            display_name="Receipt No Access",
        )
        user.set_password("correct-horse-battery")

        role = Role(
            code="receipt_no_access",
            name="Receipt no access",
        )
        role.permissions = [
            Permission(
                code="sales.create",
                description="Create point-of-sale transactions",
            )
        ]

        user.roles = [role]
        db.session.add(user)
        db.session.commit()
        username = user.username

    _login(client, username, "correct-horse-battery")

    response = client.get("/sales/1")

    assert response.status_code == 403


def test_receipt_displays_sale_items_payment_and_notes(client, app):
    with app.app_context():
        user, sale = _create_test_sale()
        username = user.username
        sale_id = sale.id
        sale_number = sale.sale_number

    _login(client, username)

    response = client.get(f"/sales/{sale_id}")

    assert response.status_code == 200
    assert sale_number.encode() in response.data
    assert b"Sale receipt" in response.data
    assert b"Items purchased" in response.data
    assert b"Payment details" in response.data
    assert b"Receipt route test" in response.data
    assert b"11.00" in response.data
    assert b"Print receipt" in response.data


def test_receipt_returns_404_for_unknown_sale(client, app):
    with app.app_context():
        user, _batch = _prepare_cashier()
        username = user.username

    _login(client, username)

    response = client.get("/sales/999999999")

    assert response.status_code == 404


def test_sales_history_links_to_receipt(client, app):
    with app.app_context():
        user, sale = _create_test_sale()
        username = user.username
        sale_id = sale.id
        sale_number = sale.sale_number

    _login(client, username)

    response = client.get("/sales")

    assert response.status_code == 200
    assert sale_number.encode() in response.data
    assert f"/sales/{sale_id}".encode() in response.data
    assert b"View receipt" in response.data
