
from decimal import Decimal

from pharmacy.extensions import db
from pharmacy.models import (
    AuditEvent,
    Customer,
    Permission,
    Role,
    Sale,
    User,
)
from pharmacy.services.sales import create_sale
from tests.test_sales_routes import _login, _prepare_cashier


def _prepare_customer_user(
    *,
    username="customer.manager",
    permissions=("customers.view", "customers.manage"),
):
    user = User(
        username=username,
        display_name="Customer Test User",
    )
    user.set_password("correct-horse-battery")

    role = Role(
        code=f"{username.replace('.', '_')}_role",
        name="Customer test role",
    )
    role.permissions = [
        Permission(
            code=code,
            description=f"Test permission: {code}",
        )
        for code in permissions
    ]

    user.roles = [role]
    db.session.add(user)
    db.session.commit()

    return user


def _create_customer(**overrides):
    values = {
        "customer_code": "CUST-TEST-000001",
        "full_name": "Ananya Rao",
        "phone": "9876543210",
        "email": "ananya@example.com",
        "address_line": "12 Market Road",
        "city": "Warangal",
        "state_region": "Telangana",
        "postal_code": "506001",
        "notes": "Customer route test",
        "is_active": True,
    }
    values.update(overrides)

    customer = Customer(**values)
    db.session.add(customer)
    db.session.commit()

    return customer


def test_customer_directory_requires_login(client):
    response = client.get("/customers")

    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_customer_directory_requires_view_permission(client, app):
    with app.app_context():
        user = _prepare_customer_user(
            username="customer.noaccess",
            permissions=(),
        )
        username = user.username

    _login(client, username, "correct-horse-battery")

    assert client.get("/customers").status_code == 403
    assert client.get("/customers/1").status_code == 403


def test_customer_management_requires_manage_permission(client, app):
    with app.app_context():
        user = _prepare_customer_user(
            username="customer.viewer",
            permissions=("customers.view",),
        )
        username = user.username

    _login(client, username, "correct-horse-battery")

    assert client.get("/customers/new").status_code == 403
    assert client.post(
        "/customers/new",
        data={"full_name": "Unauthorized Customer"},
    ).status_code == 403


def test_customer_directory_displays_search_results(client, app):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username
        customer = _create_customer()

        customer_name = customer.full_name
        customer_code = customer.customer_code
        customer_phone = customer.phone

    _login(client, username, "correct-horse-battery")

    response = client.get("/customers?q=Ananya")

    assert response.status_code == 200
    assert customer_name.encode() in response.data
    assert customer_code.encode() in response.data
    assert customer_phone.encode() in response.data


def test_customer_directory_does_not_show_next_for_exactly_25_results(
    client,
    app,
):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username

        customers = [
            Customer(
                customer_code=f"CUST-PAGE-{index:06d}",
                full_name=f"Pagination Customer {index:02d}",
                is_active=True,
            )
            for index in range(25)
        ]
        db.session.add_all(customers)
        db.session.commit()

    _login(client, username, "correct-horse-battery")

    response = client.get("/customers")

    assert response.status_code == 200
    assert b"Pagination Customer 00" in response.data
    assert b"Pagination Customer 24" in response.data
    assert b">Next</a>" not in response.data


def test_customer_can_be_created_and_audited(client, app):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username
        user_id = user.id

    _login(client, username, "correct-horse-battery")

    response = client.post(
        "/customers/new",
        data={
            "full_name": "  Meera Sharma  ",
            "phone": "9876501234",
            "email": "meera@example.com",
            "city": "Warangal",
            "state_region": "Telangana",
        },
    )

    assert response.status_code == 302
    assert "/customers/" in response.headers["Location"]

    with app.app_context():
        customer = Customer.query.filter_by(
            full_name="Meera Sharma"
        ).one()

        assert customer.customer_code.startswith("CUST-")
        assert customer.phone == "9876501234"
        assert customer.email == "meera@example.com"
        assert customer.is_active is True

        event = AuditEvent.query.filter_by(
            action="customers.customer.created",
            entity_type="customer",
            entity_id=customer.id,
        ).one()

        assert event.actor_id == user_id


def test_customer_creation_rejects_blank_name(client, app):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username

    _login(client, username, "correct-horse-battery")

    response = client.post(
        "/customers/new",
        data={"full_name": "   "},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Full name is required" in response.data

    with app.app_context():
        assert Customer.query.count() == 0
        assert AuditEvent.query.filter_by(
            action="customers.customer.created"
        ).count() == 0


def test_customer_can_be_updated_and_audited(client, app):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username
        user_id = user.id

        customer = _create_customer()
        customer_id = customer.id

    _login(client, username, "correct-horse-battery")

    response = client.post(
        f"/customers/{customer_id}/edit",
        data={
            "full_name": "Ananya Rao Updated",
            "phone": "9999999999",
            "email": "updated@example.com",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        customer = db.session.get(Customer, customer_id)

        assert customer.full_name == "Ananya Rao Updated"
        assert customer.phone == "9999999999"
        assert customer.email == "updated@example.com"

        assert AuditEvent.query.filter_by(
            actor_id=user_id,
            action="customers.customer.updated",
            entity_id=customer_id,
        ).count() == 1


def test_customer_can_be_deactivated_without_deleting_record(client, app):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username
        user_id = user.id

        customer = _create_customer()
        customer_id = customer.id

    _login(client, username, "correct-horse-battery")

    response = client.post(f"/customers/{customer_id}/deactivate")

    assert response.status_code == 302

    with app.app_context():
        customer = db.session.get(Customer, customer_id)

        assert customer is not None
        assert customer.is_active is False

        assert AuditEvent.query.filter_by(
            actor_id=user_id,
            action="customers.customer.deactivated",
            entity_id=customer_id,
        ).count() == 1


def test_customer_purchase_history_displays_linked_sale(client, app):
    with app.app_context():
        user, batch = _prepare_cashier()
        role = user.roles[0]

        role.permissions.append(
            Permission(
                code="customers.view",
                description="View customer records",
            )
        )
        db.session.flush()

        customer = _create_customer()
        customer_id = customer.id
        username = user.username

        sale = create_sale(
            sale_number="POS-CUSTOMER-HISTORY-001",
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
            idempotency_key="customer-history-test-key-001",
        )
        sale.customer_id = customer_id
        db.session.commit()

        sale_id = sale.id

    _login(client, username)

    response = client.get(f"/customers/{customer_id}")

    assert response.status_code == 200
    assert b"POS-CUSTOMER-HISTORY-001" in response.data
    assert f"/sales/{sale_id}".encode() in response.data
    assert b"Purchase history" in response.data

    with app.app_context():
        saved_sale = db.session.get(Sale, sale_id)
        assert saved_sale.customer_id == customer_id
        assert saved_sale.total_amount == Decimal("11.00")


def test_inactive_customer_remains_visible_in_history(client, app):
    with app.app_context():
        user = _prepare_customer_user()
        username = user.username

        customer = _create_customer(is_active=False)
        customer_id = customer.id

    _login(client, username, "correct-horse-battery")

    response = client.get(f"/customers/{customer_id}")

    assert response.status_code == 200
    assert b"Ananya Rao" in response.data
    assert b"Inactive" in response.data
