from datetime import datetime, timedelta, timezone

from flask import Blueprint

from pharmacy.extensions import db
from pharmacy.models import Permission, Role, User
from pharmacy.routes.auth import permission_required


def make_user(username="staff.one", password="correct-horse-battery"):
    user = User(username=username, display_name="Staff One", is_active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def test_login_success_and_post_logout(client, app):
    with app.app_context():
        user = make_user()
        user_id = user.id

    response = client.post("/auth/login", data={
        "username": "staff.one",
        "password": "correct-horse-battery",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")

    with client:
        client.get("/")
        assert b"Welcome, Staff One" in client.get("/").data
        response = client.post("/auth/logout")
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/auth/login")
        assert client.get("/").status_code == 302

    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.failed_login_count == 0
        assert user.last_login_at is not None


def test_login_rejects_invalid_password_and_locks_after_five_attempts(client, app):
    with app.app_context():
        make_user()

    for attempt in range(5):
        response = client.post("/auth/login", data={
            "username": "staff.one",
            "password": "incorrect-password",
        })
        assert response.status_code == 200

    with app.app_context():
        user = User.query.filter_by(username="staff.one").one()
        assert user.failed_login_count == 5
        assert user.locked_until is not None
        assert user.locked_until > datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)

    response = client.post("/auth/login", data={
        "username": "staff.one",
        "password": "correct-horse-battery",
    })
    assert response.status_code == 429


def test_inactive_user_cannot_login(client, app):
    with app.app_context():
        user = make_user()
        user.is_active = False
        db.session.commit()

    response = client.post("/auth/login", data={
        "username": "staff.one",
        "password": "correct-horse-battery",
    })
    assert response.status_code == 200
    assert b"Unable to sign in" in response.data


def test_permission_guard_rejects_user_without_permission(app, client):
    protected = Blueprint("test_protected", __name__)

    @protected.get("/test-protected")
    @permission_required("inventory.adjust")
    def protected_view():
        return "allowed"

    # Register test routes before the first request, as Flask requires.
    app.register_blueprint(protected)

    with app.app_context():
        user = make_user()
        role = Role(code="cashier", name="Cashier")
        permission = Permission(code="sales.create", description="Create sales")
        role.permissions.append(permission)
        user.roles.append(role)
        db.session.commit()

    response = client.post("/auth/login", data={
        "username": "staff.one",
        "password": "correct-horse-battery",
    })
    assert response.status_code == 302
    assert client.get("/test-protected").status_code == 403


def test_login_rejects_external_redirect_target(client, app):
    with app.app_context():
        make_user()
    response = client.post("/auth/login?next=https://example.com", data={
        "username": "staff.one",
        "password": "correct-horse-battery",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")
