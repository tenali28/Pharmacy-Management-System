from pharmacy.extensions import db
from pharmacy.models import AuditEvent, Category, Medicine, Permission, Role, UnitOfMeasure, User


def make_catalog_user(username="catalog.owner", permissions=("catalog.view", "catalog.manage")):
    user = User(username=username, display_name="Catalog Owner")
    user.set_password("correct-horse-battery")
    role = Role(code=f"{username.replace('.', '_')}_role", name="Catalog test role")
    role.permissions = [
        Permission(code=code, description=f"Test permission: {code}")
        for code in permissions
    ]
    user.roles.append(role)
    db.session.add(user)
    db.session.commit()


def login(client, username="catalog.owner"):
    response = client.post("/auth/login", data={
        "username": username,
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
        category_id = db.session.query(Category.id).filter_by(name="Analgesics").scalar()
        unit_id = db.session.query(UnitOfMeasure.id).filter_by(code="TABLET").scalar()

    response = client.post("/catalog/medicines", data={
        "name": "Paracetamol", "sku": "MED-TEST-001",
        "generic_name": "Paracetamol", "strength": "500 mg",
        "dosage_form": "Tablet", "category_id": str(category_id),
        "unit_id": str(unit_id), "selling_price": "2.5000",
        "reorder_level": "20.000",
    })
    assert response.status_code == 302

    response = client.get("/catalog/medicines")
    assert response.status_code == 200
    assert b"Paracetamol" in response.data
    assert b"MED-TEST-001" in response.data

    with app.app_context():
        medicine = Medicine.query.filter_by(sku="MED-TEST-001").one()
        assert medicine.is_active is True
        actions = {event.action for event in AuditEvent.query.all()}
        assert {
            "catalog.category.created", "catalog.unit.created",
            "catalog.medicine.created",
        }.issubset(actions)


def test_catalog_rejects_duplicate_category_and_invalid_medicine(client, app):
    with app.app_context():
        make_catalog_user()
    login(client)

    client.post("/catalog/categories", data={"name": "Analgesics"})
    duplicate = client.post(
        "/catalog/categories", data={"name": "Analgesics"}, follow_redirects=True
    )
    assert duplicate.status_code == 200
    assert b"category could not be created" in duplicate.data.lower()
    with app.app_context():
        assert Category.query.filter_by(name="Analgesics").count() == 1

    invalid = client.post("/catalog/medicines", data={
        "name": "Broken medicine", "category_id": "not-an-id",
        "unit_id": "1", "selling_price": "-5",
    })
    assert invalid.status_code == 302
    with app.app_context():
        assert Medicine.query.filter_by(name="Broken medicine").count() == 0


def test_catalog_manage_actions_forbidden_without_manage_permission(client, app):
    with app.app_context():
        make_catalog_user(
            username="catalog.viewer", permissions=("catalog.view",)
        )
    login(client, "catalog.viewer")
    assert client.get("/catalog/medicines").status_code == 200
    assert client.post(
        "/catalog/categories", data={"name": "Blocked"}
    ).status_code == 403


def test_medicine_deactivation_preserves_record_and_audits(client, app):
    with app.app_context():
        make_catalog_user()
        category = Category(name="Vitamins")
        unit = UnitOfMeasure(code="CAPSULE", label="Capsule")
        db.session.add_all([category, unit])
        db.session.flush()
        medicine = Medicine(
            name="Example Vitamin", category=category, unit=unit,
            selling_price="1.0000", reorder_level="0.000",
        )
        db.session.add(medicine)
        db.session.commit()
        medicine_id = medicine.id

    login(client)
    response = client.post(f"/catalog/medicines/{medicine_id}/deactivate")
    assert response.status_code == 302
    with app.app_context():
        saved = db.session.get(Medicine, medicine_id)
        assert saved is not None and saved.is_active is False
        assert AuditEvent.query.filter_by(
            action="catalog.medicine.deactivated", entity_id=medicine_id
        ).count() == 1
