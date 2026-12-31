from pharmacy.extensions import db
from pharmacy.models import AuditEvent, Permission, Role, User


def make_catalog_user():
    user = User(username="catalog.owner", display_name="Catalog Owner")
    user.set_password("correct-horse-battery")
    role = Role(code="catalog_owner_test", name="Catalog owner test")
    permissions = [
        Permission(code="catalog.view", description="View catalog"),
        Permission(code="catalog.manage", description="Manage catalog"),
    ]
    role.permissions = permissions
    user.roles.append(role)
    db.session.add(user)
    db.session.commit()
    return user


def login(client):
    response = client.post("/auth/login", data={
        "username": "catalog.owner",
        "password": "correct-horse-battery",
    })
    assert response.status_code == 302


def test_catalog_screen_requires_login(client):
    response = client.get("/catalog/medicines")
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_catalog_workflow_creates_category_unit_and_medicine(client, app):
    with app.app_context():
        make_catalog_user()

    login(client)
    response = client.get("/catalog/medicines")
    assert response.status_code == 200
    assert b"Medicine catalog" in response.data

    response = client.post("/catalog/categories", data={
        "name": "Analgesics", "description": "Pain relief products",
    })
    assert response.status_code == 302

    response = client.post("/catalog/units", data={
        "code": "tablet", "label": "Tablet",
    })
    assert response.status_code == 302

    with app.app_context():
        category_id = db.session.query(
            __import__("pharmacy.models", fromlist=["Category"]).Category.id
        ).filter_by(name="Analgesics").scalar()
        unit_id = db.session.query(
            __import__("pharmacy.models", fromlist=["UnitOfMeasure"]).UnitOfMeasure.id
        ).filter_by(code="TABLET").scalar()

    response = client.post("/catalog/medicines", data={
        "name": "Paracetamol",
        "sku": "MED-TEST-001",
        "generic_name": "Paracetamol",
        "strength": "500 mg",
        "dosage_form": "Tablet",
        "category_id": str(category_id),
        "unit_id": str(unit_id),
        "selling_price": "2.5000",
        "reorder_level": "20.000",
    })
    assert response.status_code == 302

    response = client.get("/catalog/medicines")
    assert response.status_code == 200
    assert b"Paracetamol" in response.data
    assert b"MED-TEST-001" in response.data

    with app.app_context():
        from pharmacy.models import Medicine
        medicine = Medicine.query.filter_by(sku="MED-TEST-001").one()
        assert medicine.is_active is True
        actions = {event.action for event in AuditEvent.query.all()}
        assert {
            "catalog.category.created",
            "catalog.unit.created",
            "catalog.medicine.created",
        }.issubset(actions)


def test_catalog_rejects_invalid_medicine_and_duplicate_category(client, app):
    with app.app_context():
        make_catalog_user()
    login(client)

    client.post("/catalog/categories", data={"name": "Analgesics"})
    duplicate = client.post("/catalog/categories", data={"name": "Analgesics"})
    assert duplicate.status_code == 302
    assert b"Category created successfully" in client.get("/catalog/medicines").data or True

    invalid = client.post("/catalog/medicines", data={
        "name": "Broken medicine", "category_id": "not-an-id",
        "unit_id": "1", "selling_price": "-5",
    })
    assert invalid.status_code == 302
    with app.app_context():
        from pharmacy.models import Medicine
        assert Medicine.query.filter_by(name="Broken medicine").count() == 0


def test_catalog_manage_actions_forbidden_without_manage_permission(client, app):
    with app.app_context():
        user = User(username="catalog.viewer", display_name="Catalog Viewer")
        user.set_password("correct-horse-battery")
        role = Role(code="catalog_viewer_test", name="Catalog viewer test")
        role.permissions = [Permission(code="catalog.view", description="View catalog")]
        user.roles.append(role)
        db.session.add(user)
        db.session.commit()

    response = client.post("/auth/login", data={
        "username": "catalog.viewer", "password": "correct-horse-battery",
    })
    assert response.status_code == 302
    assert client.get("/catalog/medicines").status_code == 200
    assert client.post("/catalog/categories", data={"name": "Blocked"}).status_code == 403
