import pytest
from click.testing import CliRunner

from pharmacy.extensions import db
from pharmacy.models import Permission, Role, User
from pharmacy.services.bootstrap import seed_access_control


def test_seed_access_control_creates_system_roles_and_permissions(app):
    with app.app_context():
        roles = seed_access_control()
        db.session.commit()
        assert set(roles) == {"owner", "pharmacist", "cashier", "inventory"}
        owner_codes = {item.code for item in roles["owner"].permissions}
        assert "staff.manage" in owner_codes
        assert "roles.manage" in owner_codes
        assert "inventory.inspect" in owner_codes
        assert "inventory.inspect" in {
            item.code for item in roles["pharmacist"].permissions
        }
        assert "inventory.inspect" in {
            item.code for item in roles["inventory"].permissions
        }
        assert "inventory.inspect" not in {
            item.code for item in roles["cashier"].permissions
        }
        assert Permission.query.count() == len(Permission.query.all())
        assert all(role.is_system for role in roles.values())


def test_seed_access_control_is_repeatable(app):
    with app.app_context():
        seed_access_control()
        db.session.commit()
        first_permission_count = Permission.query.count()
        first_role_count = Role.query.count()
        seed_access_control()
        db.session.commit()
        assert Permission.query.count() == first_permission_count
        assert Role.query.count() == first_role_count


def test_bootstrap_owner_creates_first_owner(app):
    runner = CliRunner()
    result = runner.invoke(
        app.cli, ["bootstrap-owner"],
        input="first.owner\nFirst Owner\nowner-password-123\nowner-password-123\n",
    )
    assert result.exit_code == 0, result.output
    with app.app_context():
        owner = User.query.filter_by(username="first.owner").one()
        assert owner.check_password("owner-password-123")
        assert {role.code for role in owner.roles} == {"owner"}
        assert owner.has_permission("staff.manage")


def test_bootstrap_owner_refuses_existing_user(app):
    with app.app_context():
        user = User(username="existing", display_name="Existing")
        user.set_password("existing-password-123")
        db.session.add(user)
        db.session.commit()

    result = CliRunner().invoke(app.cli, ["bootstrap-owner"])
    assert result.exit_code != 0
    assert "already contains a user" in result.output
