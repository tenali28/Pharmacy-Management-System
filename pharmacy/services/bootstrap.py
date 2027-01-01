
"""One-time owner bootstrap and standard access-control seeding.

Run against a newly provisioned, dedicated database:
    flask --app 'pharmacy:create_app()' bootstrap-owner

Refresh built-in permissions on an existing database:
    flask --app 'pharmacy:create_app()' sync-access-control
"""

import click
from flask.cli import with_appcontext

from ..extensions import db
from ..models import Permission, Role, User


PERMISSIONS = {
    "dashboard.view": "View the operations dashboard",
    "catalog.view": "View medicine catalog",
    "catalog.manage": "Create and update medicine catalog records",
    "inventory.view": "View inventory and batches",
    "inventory.adjust": "Adjust inventory quantities",
    "inventory.inspect": "Inspect quarantined batches and approve release or write-off",
    "procurement.manage": "Create purchase orders and receive goods",
    "sales.create": "Create point-of-sale transactions",
    "sales.view": "View sales and receipts",
    "customers.view": "View customer records and purchase history",
    "customers.manage": "Create, update, and deactivate customer records",
    "returns.process": "Process customer returns and refunds",
    "reports.view": "View operational and financial reports",
    "staff.manage": "Manage staff accounts and role assignments",
    "roles.manage": "Manage application roles and permissions",
    "audit.view": "View business audit events",
}

ROLE_PERMISSIONS = {
    "owner": tuple(PERMISSIONS),
    "pharmacist": (
        "dashboard.view",
        "catalog.view",
        "inventory.view",
        "inventory.inspect",
        "sales.create",
        "sales.view",
        "customers.view",
        "customers.manage",
        "returns.process",
        "reports.view",
    ),
    "cashier": (
        "dashboard.view",
        "catalog.view",
        "sales.create",
        "sales.view",
        "customers.view",
        "customers.manage",
    ),
    "inventory": (
        "dashboard.view",
        "catalog.view",
        "catalog.manage",
        "inventory.view",
        "inventory.adjust",
        "inventory.inspect",
        "procurement.manage",
        "reports.view",
    ),
}

ROLE_NAMES = {
    "owner": "Owner",
    "pharmacist": "Pharmacist",
    "cashier": "Cashier",
    "inventory": "Inventory and procurement",
}


def seed_access_control():
    """Create missing system permissions and roles; safe to re-run.

    Existing built-in role permission assignments are refreshed to match
    ROLE_PERMISSIONS. Custom roles are not modified.
    """
    permission_rows = {}

    for code, description in PERMISSIONS.items():
        permission = Permission.query.filter_by(code=code).one_or_none()

        if permission is None:
            permission = Permission(
                code=code,
                description=description,
            )
            db.session.add(permission)
        else:
            permission.description = description

        permission_rows[code] = permission

    db.session.flush()

    roles = {}

    for code, name in ROLE_NAMES.items():
        role = Role.query.filter_by(code=code).one_or_none()

        if role is None:
            role = Role(
                code=code,
                name=name,
                is_system=True,
            )
            db.session.add(role)
        else:
            role.name = name
            role.is_system = True

        role.description = "System-managed role"
        role.permissions = [
            permission_rows[item]
            for item in ROLE_PERMISSIONS[code]
        ]

        roles[code] = role

    db.session.flush()

    return roles


def register_cli(app):
    @app.cli.command("bootstrap-owner")
    @with_appcontext
    def bootstrap_owner():
        """Create the first owner account on an empty database."""
        if User.query.first() is not None:
            raise click.ClickException(
                "Bootstrap refused: this database already contains a user. "
                "Use the staff administration screen for subsequent accounts."
            )

        username = click.prompt("Owner username").strip()
        display_name = click.prompt("Owner display name").strip()
        password = click.prompt(
            "Owner password",
            hide_input=True,
            confirmation_prompt=True,
        )

        if len(password) < 12:
            raise click.ClickException(
                "Password must contain at least 12 characters."
            )

        if not username or len(username) > 80:
            raise click.ClickException(
                "Username must contain 1 to 80 characters."
            )

        if not display_name or len(display_name) > 150:
            raise click.ClickException(
                "Display name must contain 1 to 150 characters."
            )

        try:
            roles = seed_access_control()

            owner = User(
                username=username,
                display_name=display_name,
            )
            owner.set_password(password)
            owner.roles = [roles["owner"]]

            db.session.add(owner)
            db.session.flush()
            db.session.commit()

        except Exception:
            db.session.rollback()
            raise

        click.echo(
            f"Owner account '{owner.username}' created successfully."
        )
        click.echo(
            "Sign in through /auth/login and create named staff accounts."
        )

    @app.cli.command("sync-access-control")
    @with_appcontext
    def sync_access_control():
        """Refresh built-in permissions and role assignments."""
        try:
            roles = seed_access_control()
            db.session.commit()

        except Exception:
            db.session.rollback()
            raise

        click.echo(
            "Access control synchronized successfully."
        )
        click.echo(
            "Updated built-in roles: "
            + ", ".join(ROLE_NAMES[code] for code in roles)
        )
        click.echo(
            "Custom roles and user accounts were not modified."
        )
