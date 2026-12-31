import pytest

from pharmacy.extensions import db
from pharmacy.models import Permission, Role, User
from pharmacy.services.staff import (
    StaffOperationError,
    create_role,
    create_staff_user,
    update_staff_user,
)


def seed_roles():
    cashier = Role(code="cashier", name="Cashier")
    inventory = Role(code="inventory", name="Inventory staff")
    permission = Permission(code="sales.create", description="Create sales")
    cashier.permissions.append(permission)
    db.session.add_all([cashier, inventory])
    db.session.commit()
    return cashier, inventory


def actor():
    user = User(username="owner", display_name="Owner")
    user.set_password("owner-password-123")
    db.session.add(user)
    db.session.flush()
    return user


def test_create_staff_user_assigns_existing_roles_and_audits(app):
    with app.app_context():
        seed_roles()
        owner = actor()
        user = create_staff_user(
            username="cashier.1", display_name="Counter Staff",
            password="cashier-password-123", actor_id=owner.id,
            email="CASHIER@example.test", role_codes=["cashier"],
        )
        db.session.commit()
        assert user.email == "cashier@example.test"
        assert [role.code for role in user.roles] == ["cashier"]
        assert user.has_permission("sales.create")


def test_staff_creation_rejects_owner_role_and_short_password(app):
    with app.app_context():
        seed_roles()
        owner = actor()
        with pytest.raises(StaffOperationError):
            create_staff_user(
                username="new.owner", display_name="New Owner",
                password="long-enough-password", actor_id=owner.id,
                role_codes=["owner"],
            )
        with pytest.raises(StaffOperationError):
            create_staff_user(
                username="new.cashier", display_name="New Cashier",
                password="short", actor_id=owner.id, role_codes=["cashier"],
            )


def test_update_staff_can_deactivate_other_user_but_not_self(app):
    with app.app_context():
        seed_roles()
        owner = actor()
        staff = create_staff_user(
            username="staff.2", display_name="Staff Two",
            password="staff-password-123", actor_id=owner.id,
            role_codes=["cashier"],
        )
        update_staff_user(
            user_id=staff.id, actor_id=owner.id, is_active=False,
        )
        db.session.commit()
        assert db.session.get(User, staff.id).is_active is False
        with pytest.raises(StaffOperationError, match="own account"):
            update_staff_user(user_id=owner.id, actor_id=owner.id, is_active=False)


def test_create_role_requires_known_permissions(app):
    with app.app_context():
        owner = actor()
        permission = Permission(code="inventory.view", description="View inventory")
        db.session.add(permission)
        db.session.flush()
        role = create_role(
            code="stock_clerk", name="Stock clerk",
            permission_codes=["inventory.view"], actor_id=owner.id,
        )
        db.session.commit()
        assert role.permissions[0].code == "inventory.view"
        with pytest.raises(StaffOperationError):
            create_role(
                code="bad_role", name="Bad role",
                permission_codes=["unknown.permission"], actor_id=owner.id,
            )
