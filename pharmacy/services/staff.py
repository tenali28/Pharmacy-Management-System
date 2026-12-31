"""Staff account and role administration.

All functions flush but do not commit; callers control the transaction.
"""

import re

from ..extensions import db
from ..models import Permission, Role, User
from .audit import record_audit_event


class StaffOperationError(ValueError):
    """A staff or role request violates an access-management rule."""


def _text(value, label, limit):
    if not isinstance(value, str) or not value.strip():
        raise StaffOperationError(f"{label} is required.")
    value = value.strip()
    if len(value) > limit:
        raise StaffOperationError(f"{label} must be at most {limit} characters.")
    return value


def create_staff_user(*, username, display_name, password, actor_id,
                      email=None, role_codes=()):
    username = _text(username, "Username", 80)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", username):
        raise StaffOperationError("Username may contain letters, numbers, dots, underscores and hyphens.")
    display_name = _text(display_name, "Display name", 150)
    email = email.strip().lower() if isinstance(email, str) and email.strip() else None
    if email and ("@" not in email or len(email) > 254):
        raise StaffOperationError("Email address is invalid.")
    if User.query.filter(db.func.lower(User.username) == username.lower()).first():
        raise StaffOperationError("Username is already in use.")
    if email and User.query.filter(db.func.lower(User.email) == email).first():
        raise StaffOperationError("Email address is already in use.")
    user = User(username=username, display_name=display_name, email=email)
    try:
        user.set_password(password)
    except ValueError as exc:
        raise StaffOperationError(str(exc)) from None
    user.roles = assignable_roles(role_codes)
    db.session.add(user)
    db.session.flush()
    record_audit_event(
        actor_id=actor_id, action="staff.created", entity_type="user",
        entity_id=user.id, details={"username": user.username,
                                    "role_codes": sorted(role.code for role in user.roles)},
    )
    return user


def assignable_roles(role_codes):
    codes = {_text(code, "Role code", 60).lower() for code in role_codes}
    if "owner" in codes:
        raise StaffOperationError("The owner role cannot be assigned through staff administration.")
    roles = Role.query.filter(Role.code.in_(codes)).all() if codes else []
    found = {role.code for role in roles}
    if found != codes:
        raise StaffOperationError("One or more selected roles do not exist.")
    return roles


def update_staff_user(*, user_id, actor_id, display_name=None,
                      email=None, is_active=None, role_codes=None,
                      new_password=None):
    user = db.session.get(User, user_id)
    if user is None:
        raise StaffOperationError("Staff account was not found.")
    if user.id == actor_id and is_active is False:
        raise StaffOperationError("You cannot deactivate your own account.")
    if display_name is not None:
        user.display_name = _text(display_name, "Display name", 150)
    if email is not None:
        normalized = email.strip().lower() if email.strip() else None
        if normalized and ("@" not in normalized or len(normalized) > 254):
            raise StaffOperationError("Email address is invalid.")
        if normalized and User.query.filter(
            db.func.lower(User.email) == normalized, User.id != user.id
        ).first():
            raise StaffOperationError("Email address is already in use.")
        user.email = normalized
    if is_active is not None:
        user.is_active = bool(is_active)
        if not user.is_active:
            user.locked_until = None
    if role_codes is not None:
        if user.id == actor_id and not any(
            role.code == "owner" for role in user.roles
        ) and "owner" in role_codes:
            raise StaffOperationError("Owner role assignment is not permitted here.")
        user.roles = assignable_roles(role_codes)
    if new_password:
        try:
            user.set_password(new_password)
        except ValueError as exc:
            raise StaffOperationError(str(exc)) from None
        user.failed_login_count = 0
        user.locked_until = None
    db.session.flush()
    record_audit_event(
        actor_id=actor_id, action="staff.updated", entity_type="user",
        entity_id=user.id,
        details={"is_active": user.is_active,
                 "role_codes": sorted(role.code for role in user.roles),
                 "password_reset": bool(new_password)},
    )
    return user


def create_role(*, code, name, description=None, permission_codes=(),
                actor_id):
    code = _text(code, "Role code", 60).lower()
    name = _text(name, "Role name", 100)
    if code == "owner":
        raise StaffOperationError("The owner role is reserved for bootstrap.")
    if Role.query.filter_by(code=code).first():
        raise StaffOperationError("Role code already exists.")
    permissions = Permission.query.filter(Permission.code.in_(set(permission_codes))).all()
    if {item.code for item in permissions} != set(permission_codes):
        raise StaffOperationError("One or more permissions do not exist.")
    role = Role(code=code, name=name, description=description, permissions=permissions)
    db.session.add(role)
    db.session.flush()
    record_audit_event(
        actor_id=actor_id, action="role.created", entity_type="role",
        entity_id=role.id,
        details={"code": code, "permissions": sorted(item.code for item in permissions)},
    )
    return role
