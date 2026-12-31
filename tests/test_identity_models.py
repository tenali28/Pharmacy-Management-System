from pharmacy.extensions import db
from pharmacy.models import Permission, Role, User


def test_password_hashing_and_permission_assignment(app):
    with app.app_context():
        user = User(username="cashier.one", display_name="Cashier One")
        user.set_password("a-long-test-password")
        role = Role(code="cashier", name="Cashier")
        permission = Permission(code="sales.create", description="Create sales")
        role.permissions.append(permission)
        user.roles.append(role)
        db.session.add(user)
        db.session.commit()

        assert user.check_password("a-long-test-password")
        assert not user.check_password("incorrect-password")
        assert user.has_permission("sales.create")
        assert not user.has_permission("inventory.adjust")


def test_password_policy_rejects_short_password(app):
    with app.app_context():
        user = User(username="short.password", display_name="Short Password")
        try:
            user.set_password("too-short")
        except ValueError as error:
            assert "12 characters" in str(error)
        else:
            raise AssertionError("Short password was accepted")
