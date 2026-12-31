"""Protected staff account administration screens."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import Role, User
from ..services.staff import StaffOperationError, create_staff_user, update_staff_user
from .auth import permission_required


bp = Blueprint("staff", __name__, url_prefix="/staff")


@bp.get("/")
@login_required
@permission_required("staff.manage")
def index():
    users = User.query.order_by(User.username.asc()).all()
    roles = Role.query.order_by(Role.name.asc()).all()
    return render_template("staff/index.html", users=users, roles=roles)


@bp.post("/")
@login_required
@permission_required("staff.manage")
def create():
    role_codes = request.form.getlist("role_codes")
    try:
        create_staff_user(
            username=request.form.get("username", ""),
            display_name=request.form.get("display_name", ""),
            password=request.form.get("password", ""),
            email=request.form.get("email"),
            role_codes=role_codes,
            actor_id=current_user.id,
        )
        db.session.commit()
        flash("Staff account created.", "success")
    except StaffOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        bp.logger.exception("Could not create staff account")
        flash("The staff account could not be created.", "error")
    return redirect(url_for("staff.index"))


@bp.post("/<int:user_id>/deactivate")
@login_required
@permission_required("staff.manage")
def deactivate(user_id):
    try:
        update_staff_user(
            user_id=user_id, actor_id=current_user.id, is_active=False,
        )
        db.session.commit()
        flash("Staff account deactivated.", "success")
    except StaffOperationError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        bp.logger.exception("Could not deactivate staff account")
        flash("The staff account could not be deactivated.", "error")
    return redirect(url_for("staff.index"))
